#!/usr/bin/env python3
"""Automatic active-set window detection from MediaPipe Pose landmark signals.

Detects the working set's [start_s, end_s] purely from landmark kinematics and
the tracked exercise signal, without manual start/end timestamps:

1. Settled-in-station detection: establishes the athlete's reference working
   posture (mid-hip, mid-shoulder, torso scale) from the highest-scoring active
   and macro-stable window, then builds an adaptive `settled_mask` that allows
   periodic in-set torso motion (e.g. hack squat calf raise, squat) while
   rejecting walk-in, sit-down, lean-to-grab, and dismount/walk-out.
2. Cycle extraction inside settled segments: finds candidate trough->peak->trough
   cycles restricted to settled frames and trims flat velocity tails so true
   inter-cycle stillness/rest gaps are measured accurately.
3. Regular working-set run selection: splits candidate cycles on unsettled
   breaks or sustained stillness, scores runs by cycle count + amplitude/period/
   operating-band consistency, and trims clear non-working boundary outliers
   (operating-band shifts, amplitude spikes, tiny setup twitches) while
   preserving slow or slightly shortened fatiguing final reps.
4. Confidence scoring: reports a transparent [0, 1] score, tier (high/medium/low),
   and diagnostic reasons reflecting signal visibility, cycle regularity, and
   posture stability.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd


def _savgol_smooth(y: np.ndarray, window: int, polyorder: int = 2) -> np.ndarray:
    """Zero-phase Savitzky-Golay filter (pure NumPy, matches pose.py)."""
    n = len(y)
    if n < 5:
        return y.copy()
    w = min(window, n if n % 2 == 1 else n - 1)
    if w < polyorder + 2:
        w = polyorder + 2
        if w % 2 == 0:
            w += 1
    if w > n:
        return y.copy()
    half = w // 2
    x = np.arange(-half, half + 1, dtype=np.float64)
    A = np.vander(x, N=polyorder + 1, increasing=True)
    coeffs = np.linalg.pinv(A)[0]
    padded = np.pad(y, (half, half), mode="edge")
    return np.convolve(padded, coeffs[::-1], mode="valid")


def _interp_nan(arr: np.ndarray) -> np.ndarray:
    out = arr.astype(np.float64).copy()
    mask = np.isfinite(out)
    if not np.any(mask):
        return np.zeros_like(out)
    if np.all(mask):
        return out
    idx = np.arange(len(out))
    out[~mask] = np.interp(idx[~mask], idx[mask], out[mask])
    return out


def _rolling_median(arr: np.ndarray, win: int) -> np.ndarray:
    if win <= 1 or len(arr) < 3:
        return arr.copy()
    return (
        pd.Series(arr)
        .rolling(window=win, center=True, min_periods=1)
        .median()
        .to_numpy(dtype=np.float64)
    )


def _midpoint_px(
    df: pd.DataFrame, joint_base: str, width: int, height: int
) -> tuple[np.ndarray, np.ndarray]:
    """Visibility-weighted midpoint (N, 2) in px and combined visibility (N,)."""
    lx = df[f"left_{joint_base}_x"].to_numpy(dtype=np.float64) * width
    ly = df[f"left_{joint_base}_y"].to_numpy(dtype=np.float64) * height
    lv = df[f"left_{joint_base}_vis"].to_numpy(dtype=np.float64)

    rx = df[f"right_{joint_base}_x"].to_numpy(dtype=np.float64) * width
    ry = df[f"right_{joint_base}_y"].to_numpy(dtype=np.float64) * height
    rv = df[f"right_{joint_base}_vis"].to_numpy(dtype=np.float64)

    lp = np.stack([lx, ly], axis=1)
    rp = np.stack([rx, ry], axis=1)

    pts = np.full_like(lp, np.nan)
    vis = np.maximum(lv, rv)

    both = (lv >= 0.35) & (rv >= 0.35) & np.isfinite(lx) & np.isfinite(rx)
    only_l = (lv >= 0.35) & ~both & np.isfinite(lx)
    only_r = (rv >= 0.35) & ~both & ~only_l & np.isfinite(rx)

    pts[both] = 0.5 * (lp[both] + rp[both])
    pts[only_l] = lp[only_l]
    pts[only_r] = rp[only_r]

    neither = ~both & ~only_l & ~only_r
    use_l = neither & (lv >= rv) & np.isfinite(lx)
    use_r = neither & (rv > lv) & np.isfinite(rx)
    pts[use_l] = lp[use_l]
    pts[use_r] = rp[use_r]
    return pts, vis


def _clean_boolean_mask(mask: np.ndarray, max_gap_frames: int, min_run_frames: int) -> np.ndarray:
    """Close brief False gaps inside True runs, then drop tiny True islands."""
    out = mask.astype(bool).copy()
    n = len(out)
    if n == 0:
        return out

    # Fill short False gaps flanked by True
    i = 0
    while i < n:
        if not out[i]:
            j = i
            while j < n and not out[j]:
                j += 1
            if i > 0 and j < n and (j - i) <= max_gap_frames:
                out[i:j] = True
            i = j
        else:
            i += 1

    # Drop short True islands
    i = 0
    while i < n:
        if out[i]:
            j = i
            while j < n and out[j]:
                j += 1
            if (j - i) < min_run_frames:
                out[i:j] = False
            i = j
        else:
            i += 1

    return out


def _contiguous_true_segments(mask: np.ndarray) -> list[tuple[int, int]]:
    """Return inclusive (start_idx, end_idx) spans where mask is True."""
    segs: list[tuple[int, int]] = []
    n = len(mask)
    i = 0
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            segs.append((i, j - 1))
            i = j
        else:
            i += 1
    return segs


def _extract_segment_cycles(
    sig_conc: np.ndarray,
    sig_vis: np.ndarray,
    time_s: np.ndarray,
    seg_start: int,
    seg_end: int,
    fps: float,
    min_abs_rom: float,
    working_range: float,
    seg_id: int,
) -> list[dict[str, Any]]:
    """Extract candidate trough->peak->trough cycles within a settled segment."""
    seg = sig_conc[seg_start : seg_end + 1]
    t_seg = time_s[seg_start : seg_end + 1]
    n = len(seg)
    if n < int(fps * 0.8):
        return []

    hyst = max(0.22 * working_range, 0.55 * min_abs_rom)

    extrema: list[tuple[str, int, float]] = []
    state = "INIT"
    run_min_val, run_min_idx = float(seg[0]), 0
    run_max_val, run_max_idx = float(seg[0]), 0

    for i in range(1, n):
        v = float(seg[i])
        if state == "INIT":
            if v < run_min_val:
                run_min_val, run_min_idx = v, i
            if v > run_max_val:
                run_max_val, run_max_idx = v, i
            if v - run_min_val >= hyst:
                extrema.append(("min", run_min_idx, run_min_val))
                state = "RISING"
                run_max_val, run_max_idx = v, i
            elif run_max_val - v >= hyst:
                extrema.append(("max", run_max_idx, run_max_val))
                state = "FALLING"
                run_min_val, run_min_idx = v, i
        elif state == "RISING":
            if v > run_max_val:
                run_max_val, run_max_idx = v, i
            elif run_max_val - v >= hyst:
                extrema.append(("max", run_max_idx, run_max_val))
                state = "FALLING"
                run_min_val, run_min_idx = v, i
        elif state == "FALLING":
            if v < run_min_val:
                run_min_val, run_min_idx = v, i
            elif v - run_min_val >= hyst:
                extrema.append(("min", run_min_idx, run_min_val))
                state = "RISING"
                run_max_val, run_max_idx = v, i

    # Finalize trailing extremum cleanly
    if state == "FALLING" and run_min_idx > (extrema[-1][1] if extrema else 0):
        extrema.append(("min", run_min_idx, run_min_val))
    elif state == "RISING" and run_max_idx > (extrema[-1][1] if extrema else 0):
        if extrema and extrema[-1][0] == "min" and (run_max_val - extrema[-1][2]) >= min_abs_rom:
            extrema.append(("max", run_max_idx, run_max_val))

    dt_seg = np.gradient(t_seg)
    dt_seg = np.where(dt_seg <= 1e-6, 1.0 / fps, dt_seg)
    vel_seg = np.gradient(seg) / dt_seg

    cycles: list[dict[str, Any]] = []
    for k in range(len(extrema) - 1):
        if extrema[k][0] != "min" or extrema[k + 1][0] != "max":
            continue
        b_loc, b_val = extrema[k][1], extrema[k][2]
        t_loc, t_val = extrema[k + 1][1], extrema[k + 1][2]
        has_ecc = (k + 2 < len(extrema)) and (extrema[k + 2][0] == "min")
        if has_ecc:
            e_loc, e_val = extrema[k + 2][1], extrema[k + 2][2]
        else:
            e_loc = min(n - 1, t_loc + max(1, t_loc - b_loc))
            e_val = float(seg[e_loc])

        rom_up = t_val - b_val
        rom_down = t_val - e_val
        dur_up = float(t_seg[t_loc] - t_seg[b_loc])
        dur_tot = float(t_seg[e_loc] - t_seg[b_loc])

        if rom_up < min_abs_rom or dur_up < 0.25 or dur_tot < 0.45:
            continue

        # Trim flat zero-velocity pauses at cycle edges to measure true active motion
        up_vel = vel_seg[b_loc : t_loc + 1]
        pv_up = float(np.max(up_vel)) if len(up_vel) > 0 else 0.0
        act_start_loc = b_loc
        for j in range(b_loc, t_loc):
            if vel_seg[j] >= 0.12 * max(pv_up, 1e-6) and (seg[j] - b_val) >= 0.05 * rom_up:
                act_start_loc = max(b_loc, j - 1)
                break
            if (seg[j] - b_val) >= 0.12 * rom_up:
                act_start_loc = max(b_loc, j - 1)
                break

        act_end_loc = t_loc
        if has_ecc and rom_down >= 0.30 * rom_up:
            dn_vel = -vel_seg[t_loc : e_loc + 1]
            pv_dn = float(np.max(dn_vel)) if len(dn_vel) > 0 else 0.0
            act_end_loc = e_loc
            for j in range(e_loc, t_loc, -1):
                if (-vel_seg[j]) >= 0.12 * max(pv_dn, 1e-6) and (seg[j] - e_val) >= 0.05 * rom_down:
                    act_end_loc = min(e_loc, j + 1)
                    break
                if (seg[j] - e_val) >= 0.12 * rom_down:
                    act_end_loc = min(e_loc, j + 1)
                    break

        b_idx = seg_start + b_loc
        t_idx = seg_start + t_loc
        e_idx = seg_start + e_loc
        act_start_idx = seg_start + act_start_loc
        act_end_idx = seg_start + act_end_loc

        cycles.append(
            {
                "seg_id": seg_id,
                "seg_start": seg_start,
                "seg_end": seg_end,
                "b_idx": b_idx,
                "t_idx": t_idx,
                "e_idx": e_idx,
                "act_start_idx": act_start_idx,
                "act_end_idx": act_end_idx,
                "b_s": float(time_s[b_idx]),
                "t_s": float(time_s[t_idx]),
                "e_s": float(time_s[e_idx]),
                "act_start_s": float(time_s[act_start_idx]),
                "act_end_s": float(time_s[act_end_idx]),
                "act_dur_s": max(0.1, float(time_s[act_end_idx] - time_s[act_start_idx])),
                "tot_dur_s": max(0.1, float(time_s[e_idx] - time_s[b_idx])),
                "rom": float(rom_up),
                "bot_val": float(b_val),
                "top_val": float(t_val),
                "mean_vis": float(np.mean(sig_vis[b_idx : e_idx + 1])),
            }
        )

    return cycles


def _iqr(vals: list[float] | np.ndarray) -> float:
    arr = np.asarray(vals, dtype=np.float64)
    if len(arr) < 2:
        return 0.0
    q75, q25 = np.percentile(arr, [75, 25])
    return float(q75 - q25)


def _score_run(run: list[dict[str, Any]]) -> dict[str, float]:
    """Score a contiguous run of candidate cycles by count and regularity."""
    k = len(run)
    roms = [c["rom"] for c in run]
    durs = [c["act_dur_s"] for c in run]
    bots = [c["bot_val"] for c in run]
    tops = [c["top_val"] for c in run]

    med_rom = float(np.median(roms))
    med_dur = float(np.median(durs))

    rom_iqr_ratio = _iqr(roms) / max(med_rom, 1e-6)
    dur_iqr_ratio = _iqr(durs) / max(med_dur, 1e-6)
    band_spread = (_iqr(bots) + _iqr(tops)) / max(med_rom, 1e-6)

    amp_cons = math.exp(-1.1 * rom_iqr_ratio)
    per_cons = math.exp(-0.7 * dur_iqr_ratio)
    band_cons = math.exp(-0.9 * band_spread)
    regularity = 0.40 * amp_cons + 0.30 * per_cons + 0.30 * band_cons

    # Prefer runs with >= 3 consistent cycles; penalize 1-2 cycle isolated wiggles
    count_weight = float(k) if k >= 3 else 0.5 * float(k)
    score = count_weight * (0.30 + 0.70 * regularity)

    return {
        "score": score,
        "regularity": regularity,
        "amp_cons": amp_cons,
        "per_cons": per_cons,
        "band_cons": band_cons,
        "rom_iqr_ratio": rom_iqr_ratio,
        "dur_iqr_ratio": dur_iqr_ratio,
        "band_spread": band_spread,
        "med_rom": med_rom,
        "med_dur": med_dur,
    }


def _is_boundary_outlier(c: dict[str, Any], interior: list[dict[str, Any]]) -> str | None:
    """Return a reason string if a leading/trailing boundary cycle is a non-set outlier.

    Fatigue-safe: slower durations or moderately shortened final reps (down to ~40%
    ROM within the same operating band) are NOT rejected.
    """
    med_rom = float(np.median([x["rom"] for x in interior]))
    med_dur = float(np.median([x["act_dur_s"] for x in interior]))
    med_bot = float(np.median([x["bot_val"] for x in interior]))
    med_top = float(np.median([x["top_val"] for x in interior]))
    scale = max(med_rom, 1e-6)

    # 1) Whole operating band shifted (e.g. handle adjustment, racking)
    top_shift = abs(c["top_val"] - med_top) / scale
    bot_shift = abs(c["bot_val"] - med_bot) / scale
    if top_shift > 0.65 and bot_shift > 0.65:
        return f"operating_band_shift(top={top_shift:.2f},bot={bot_shift:.2f})"
    if top_shift > 1.15 or bot_shift > 1.15:
        return f"extremum_band_jump(top={top_shift:.2f},bot={bot_shift:.2f})"

    # 2) Massive amplitude spike (e.g. mounting/dismounting machine)
    if c["rom"] > 2.0 * med_rom:
        return f"amplitude_spike(rom={c['rom']:.2f}>{2.0 * med_rom:.2f})"

    # 3) Tiny / overly brief twitch (fatigue slows reps down, never tiny rapid blips)
    if c["rom"] < 0.35 * med_rom:
        return f"tiny_rom(rom={c['rom']:.2f}<{0.35 * med_rom:.2f})"
    if c["act_dur_s"] < 0.35 * med_dur and c["rom"] < 0.60 * med_rom:
        return f"brief_setup_blip(dur={c['act_dur_s']:.2f}s,rom={c['rom']:.2f})"

    return None


def detect_active_set(
    df: pd.DataFrame,
    sig_conc: np.ndarray,
    sig_vis: np.ndarray,
    width: int,
    height: int,
    fps: float,
    torso_px: float,
    min_abs_rom: float,
) -> dict[str, Any]:
    """Detect the active working set [start_s, end_s] from full-clip landmarks."""
    n = len(df)
    if n < 5:
        return {
            "applied": False,
            "start_idx": 0,
            "end_idx": max(0, n - 1),
            "start_s": 0.0,
            "end_s": float(df["time_s"].iloc[-1]) if n else 0.0,
            "full_duration_s": float(df["time_s"].iloc[-1]) if n else 0.0,
            "confidence": "low",
            "confidence_score": 0.0,
            "reasons": ["clip too short for active-set detection"],
        }

    time_s = df["time_s"].to_numpy(dtype=np.float64)
    duration_s = float(time_s[-1] - time_s[0])
    pose_ok = df["pose_detected"].to_numpy() == 1

    # --- Stage 1: Settled-in-station / anchor posture detection ---
    mid_h, h_vis = _midpoint_px(df, "hip", width, height)
    mid_s, s_vis = _midpoint_px(df, "shoulder", width, height)
    torso_ok = pose_ok & (h_vis >= 0.30) & (s_vis >= 0.30)

    win_fine = max(5, int(round(fps * 0.45)) | 1)
    hx = _savgol_smooth(_interp_nan(mid_h[:, 0]), win_fine)
    hy = _savgol_smooth(_interp_nan(mid_h[:, 1]), win_fine)
    sx = _savgol_smooth(_interp_nan(mid_s[:, 0]), win_fine)
    sy = _savgol_smooth(_interp_nan(mid_s[:, 1]), win_fine)
    torso_t = np.hypot(sx - hx, sy - hy) / max(torso_px, 1.0)

    dt = np.gradient(time_s)
    dt = np.where(dt <= 1e-6, 1.0 / fps, dt)
    hip_speed = np.hypot(np.gradient(hx) / dt, np.gradient(hy) / dt) / max(torso_px, 1.0)
    sh_speed = np.hypot(np.gradient(sx) / dt, np.gradient(sy) / dt) / max(torso_px, 1.0)
    body_speed = 0.5 * (hip_speed + sh_speed)

    # Macro (2.5s rolling median) removes rep-frequency torso oscillation
    win_macro = max(7, int(round(fps * 2.5)) | 1)
    hx_m = _rolling_median(hx, win_macro)
    hy_m = _rolling_median(hy, win_macro)
    sx_m = _rolling_median(sx, win_macro)
    sy_m = _rolling_median(sy, win_macro)
    torso_m = _rolling_median(torso_t, win_macro)
    macro_speed = 0.5 * (
        np.hypot(np.gradient(hx_m) / dt, np.gradient(hy_m) / dt)
        + np.hypot(np.gradient(sx_m) / dt, np.gradient(sy_m) / dt)
    ) / max(torso_px, 1.0)

    # Locate core active & macro-stable window to define reference working posture
    win_s = min(max(5.0, 0.22 * duration_s), 9.0)
    win_frames = min(n, max(int(round(win_s * fps)), 15))
    step_frames = max(1, int(round(0.5 * fps)))

    win_scores: list[tuple[float, int, int]] = []
    for i0 in range(0, max(1, n - win_frames + 1), step_frames):
        i1 = min(n, i0 + win_frames)
        if float(np.mean(torso_ok[i0:i1])) < 0.75:
            continue
        seg_sig = sig_conc[i0:i1]
        sig_rng = float(np.percentile(seg_sig, 95) - np.percentile(seg_sig, 5))
        detrend = seg_sig - float(np.median(seg_sig))
        crossings = int(np.sum(np.diff(np.signbit(detrend))))

        macro_drift = float(np.percentile(macro_speed[i0:i1], 90)) + 0.5 * float(
            np.percentile(torso_m[i0:i1], 95) - np.percentile(torso_m[i0:i1], 5)
        )
        pos_spread = (
            math.hypot(_iqr(hx_m[i0:i1]), _iqr(hy_m[i0:i1]))
            + math.hypot(_iqr(sx_m[i0:i1]), _iqr(sy_m[i0:i1]))
        ) / max(torso_px, 1.0)

        activity = min(sig_rng / max(min_abs_rom, 1e-6), 4.0)
        osc_bonus = min(crossings / 4.0, 1.5) if crossings >= 2 else 0.25
        sc = (activity * osc_bonus) / (0.04 + macro_drift + pos_spread)
        win_scores.append((sc, i0, i1))

    core_mask = np.zeros(n, dtype=bool)
    if win_scores:
        best_sc = max(w[0] for w in win_scores)
        for sc, i0, i1 in win_scores:
            if sc >= 0.55 * best_sc:
                core_mask[i0:i1] = True
    if np.sum(core_mask) < 15:
        core_mask[int(0.30 * n) : int(0.70 * n)] = True
    core_valid = core_mask & torso_ok
    if np.sum(core_valid) < 10:
        core_valid = torso_ok if np.sum(torso_ok) >= 10 else np.ones(n, dtype=bool)

    ref_hx = float(np.median(hx[core_valid]))
    ref_hy = float(np.median(hy[core_valid]))
    ref_sx = float(np.median(sx[core_valid]))
    ref_sy = float(np.median(sy[core_valid]))
    ref_torso = float(np.median(torso_t[core_valid]))

    hip_dev = np.hypot(hx - ref_hx, hy - ref_hy) / max(torso_px, 1.0)
    sh_dev = np.hypot(sx - ref_sx, sy - ref_sy) / max(torso_px, 1.0)
    torso_dev = np.abs(torso_t - ref_torso)

    # Adaptive thresholds anchored to core working-posture scatter (handles both
    # rock-solid seated machines and moving-torso exercises like hack-squat/squat)
    hip_thr = float(np.clip(max(0.14, 1.55 * float(np.percentile(hip_dev[core_valid], 90))), 0.14, 0.45))
    sh_thr = float(np.clip(max(0.11, 1.55 * float(np.percentile(sh_dev[core_valid], 90))), 0.11, 0.45))
    torso_thr = float(np.clip(max(0.16, 1.55 * float(np.percentile(torso_dev[core_valid], 90))), 0.16, 0.35))
    spd_thr = float(np.clip(max(0.45, 2.20 * float(np.percentile(body_speed[core_valid], 90))), 0.45, 1.40))

    raw_settled = (
        torso_ok
        & (hip_dev <= hip_thr)
        & (sh_dev <= sh_thr)
        & (torso_dev <= torso_thr)
        & (body_speed <= spd_thr)
    )
    settled_mask = _clean_boolean_mask(
        raw_settled,
        max_gap_frames=max(2, int(round(0.35 * fps))),
        min_run_frames=max(5, int(round(1.0 * fps))),
    )
    settled_segs = _contiguous_true_segments(settled_mask)

    # --- Stage 2: Candidate cycle extraction inside settled segments ---
    # Compute working range exclusively from settled frames (avoids walk-in spikes)
    settled_ranges: list[float] = []
    win_rng = max(int(round(fps * 6.0)), 30)
    step_rng = max(1, win_rng // 4)
    for s0, s1 in settled_segs:
        seg_len = s1 - s0 + 1
        if seg_len <= win_rng:
            seg = sig_conc[s0 : s1 + 1]
            settled_ranges.append(float(np.percentile(seg, 95) - np.percentile(seg, 5)))
        else:
            for k0 in range(s0, s1 - win_rng + 2, step_rng):
                seg = sig_conc[k0 : k0 + win_rng]
                settled_ranges.append(float(np.percentile(seg, 95) - np.percentile(seg, 5)))

    working_range = (
        float(np.percentile(settled_ranges, 75))
        if settled_ranges
        else float(np.percentile(sig_conc, 95) - np.percentile(sig_conc, 5))
    )

    all_cycles: list[dict[str, Any]] = []
    for seg_id, (s0, s1) in enumerate(settled_segs):
        all_cycles.extend(
            _extract_segment_cycles(
                sig_conc=sig_conc,
                sig_vis=sig_vis,
                time_s=time_s,
                seg_start=s0,
                seg_end=s1,
                fps=fps,
                min_abs_rom=min_abs_rom,
                working_range=working_range,
                seg_id=seg_id,
            )
        )

    # Fallback if no cycles detected inside settled segments
    if not all_cycles:
        if settled_segs:
            best_seg = max(settled_segs, key=lambda ab: ab[1] - ab[0])
            s_idx, e_idx = best_seg
            return {
                "applied": True,
                "fallback": "longest_settled_segment",
                "start_idx": int(s_idx),
                "end_idx": int(e_idx),
                "start_s": round(float(time_s[s_idx]), 3),
                "end_s": round(float(time_s[e_idx]), 3),
                "full_duration_s": round(duration_s, 3),
                "trimmed_lead_s": round(float(time_s[s_idx] - time_s[0]), 3),
                "trimmed_tail_s": round(float(time_s[-1] - time_s[e_idx]), 3),
                "confidence": "low",
                "confidence_score": 0.20,
                "reasons": [
                    "no regular tracked-signal cycles detected inside settled segments",
                    "fell back to longest settled-posture segment",
                ],
                "diagnostics": {
                    "settled_segments_s": [[round(float(time_s[a]), 2), round(float(time_s[b]), 2)] for a, b in settled_segs],
                    "candidate_cycles": 0,
                    "selected_run_cycles": 0,
                },
            }
        return {
            "applied": False,
            "fallback": "full_clip",
            "start_idx": 0,
            "end_idx": n - 1,
            "start_s": round(float(time_s[0]), 3),
            "end_s": round(float(time_s[-1]), 3),
            "full_duration_s": round(duration_s, 3),
            "trimmed_lead_s": 0.0,
            "trimmed_tail_s": 0.0,
            "confidence": "low",
            "confidence_score": 0.0,
            "reasons": ["no settled posture segment or regular cycles detected; kept full clip"],
            "diagnostics": {
                "settled_segments_s": [],
                "candidate_cycles": 0,
                "selected_run_cycles": 0,
            },
        }

    # --- Stage 3: Group cycles into contiguous runs & pick working set ---
    med_act_dur = float(np.median([c["act_dur_s"] for c in all_cycles]))
    max_rest_s = float(np.clip(max(3.5, 1.5 * med_act_dur), 3.5, 4.5))

    # Measure true sustained stillness between cycles (a slow eccentric or missed
    # sub-peak moves through substantial ROM and is NOT sustained rest).
    quiet_win = max(5, int(round(1.0 * fps)))
    sig_series = pd.Series(sig_conc)
    roll_rng_1s = (
        sig_series.rolling(window=quiet_win, center=True, min_periods=1).max()
        - sig_series.rolling(window=quiet_win, center=True, min_periods=1).min()
    ).to_numpy(dtype=np.float64)
    quiet_thresh = max(0.28 * working_range, 0.70 * min_abs_rom)
    is_quiet = roll_rng_1s <= quiet_thresh

    def _longest_quiet_s(i0: int, i1: int) -> float:
        if i1 <= i0:
            return 0.0
        best_s = 0.0
        k = i0
        while k <= i1:
            if is_quiet[k]:
                j = k
                while j <= i1 and is_quiet[j]:
                    j += 1
                dur = float(time_s[j - 1] - time_s[k])
                if dur > best_s:
                    best_s = dur
                k = j
            else:
                k += 1
        return best_s

    runs: list[list[dict[str, Any]]] = [[all_cycles[0]]]
    for prev_c, cur_c in zip(all_cycles, all_cycles[1:]):
        raw_gap_s = cur_c["act_start_s"] - prev_c["act_end_s"]
        quiet_gap_s = _longest_quiet_s(prev_c["act_end_idx"], cur_c["act_start_idx"])
        same_seg = prev_c["seg_id"] == cur_c["seg_id"]
        if same_seg and quiet_gap_s <= max_rest_s and raw_gap_s <= 2.5 * max_rest_s:
            runs[-1].append(cur_c)
        else:
            runs.append([cur_c])

    scored_runs = [(r, _score_run(r)) for r in runs]
    best_run, best_stats = max(scored_runs, key=lambda rs: rs[1]["score"])
    best_run = list(best_run)

    # Trim clear non-working outlier cycles from leading / trailing edges only
    trimmed_edges: list[str] = []
    while len(best_run) >= 3:
        interior = best_run[1:-1] if len(best_run) >= 5 else best_run[1:]
        reason = _is_boundary_outlier(best_run[0], interior)
        if reason is not None:
            trimmed_edges.append(f"lead@{best_run[0]['b_s']:.2f}s:{reason}")
            best_run.pop(0)
        else:
            break

    while len(best_run) >= 3:
        interior = best_run[1:-1] if len(best_run) >= 5 else best_run[:-1]
        reason = _is_boundary_outlier(best_run[-1], interior)
        if reason is not None:
            trimmed_edges.append(f"tail@{best_run[-1]['e_s']:.2f}s:{reason}")
            best_run.pop()
        else:
            break

    final_stats = _score_run(best_run)

    # --- Stage 4: Exact crop indices with flat-tail trim + safe edge padding ---
    first_c = best_run[0]
    last_c = best_run[-1]
    pad_frames = max(2, int(round(0.25 * fps)))

    # If the first/last cycle's raw trough sits far out in a flat pause (>0.8s),
    # anchor near the active movement start/end while retaining the turnaround.
    raw_start = first_c["b_idx"]
    if (first_c["act_start_s"] - first_c["b_s"]) > 0.8:
        raw_start = max(first_c["b_idx"], first_c["act_start_idx"] - int(round(0.45 * fps)))

    raw_end = last_c["e_idx"]
    if (last_c["e_s"] - last_c["act_end_s"]) > 0.8:
        raw_end = min(last_c["e_idx"], last_c["act_end_idx"] + int(round(0.45 * fps)))

    # Find immediate neighboring excluded cycles (if any) in all_cycles to avoid leaking them in
    first_pos = all_cycles.index(first_c)
    last_pos = all_cycles.index(last_c)
    min_allowed_idx = first_c["seg_start"]
    if first_pos > 0 and all_cycles[first_pos - 1]["seg_id"] == first_c["seg_id"]:
        prev_excl = all_cycles[first_pos - 1]
        min_allowed_idx = max(min_allowed_idx, prev_excl["act_end_idx"] + 1)

    max_allowed_idx = last_c["seg_end"]
    if last_pos + 1 < len(all_cycles) and all_cycles[last_pos + 1]["seg_id"] == last_c["seg_id"]:
        next_excl = all_cycles[last_pos + 1]
        max_allowed_idx = min(max_allowed_idx, next_excl["act_start_idx"] - 1)

    crop_start_idx = max(min_allowed_idx, raw_start - pad_frames)
    crop_end_idx = min(max_allowed_idx, raw_end + pad_frames)
    if crop_end_idx <= crop_start_idx:
        crop_start_idx, crop_end_idx = first_c["b_idx"], last_c["e_idx"]

    # --- Stage 5: Transparent confidence score & explanation ---
    crop_slice = slice(crop_start_idx, crop_end_idx + 1)
    mean_sig_vis = float(np.mean(sig_vis[crop_slice]))
    settled_frac = float(np.mean(raw_settled[crop_slice]))
    vis_factor = float(np.clip(0.15 + 0.85 * (mean_sig_vis - 0.15) / 0.65, 0.15, 1.0))
    count_factor = float(np.clip(len(best_run) / 4.0, 0.25, 1.0))
    regularity = float(final_stats["regularity"])

    conf_score = round(
        float(vis_factor * (0.55 * regularity + 0.25 * settled_frac + 0.20 * count_factor)),
        3,
    )
    if conf_score >= 0.72 and mean_sig_vis >= 0.65:
        conf_tier = "high"
    elif conf_score >= 0.45 and mean_sig_vis >= 0.40:
        conf_tier = "medium"
    else:
        conf_tier = "low"

    reasons: list[str] = []
    if mean_sig_vis < 0.40:
        reasons.append(f"severe tracked-signal occlusion (mean sig_vis={mean_sig_vis:.2f})")
    elif mean_sig_vis < 0.65:
        reasons.append(f"moderate tracked-signal occlusion (mean sig_vis={mean_sig_vis:.2f})")
    else:
        reasons.append(f"clean tracked-signal visibility (mean sig_vis={mean_sig_vis:.2f})")

    reasons.append(
        f"{len(best_run)} settled cycles (regularity={regularity:.2f}, "
        f"rom_iqr/med={final_stats['rom_iqr_ratio']:.2f}, dur_iqr/med={final_stats['dur_iqr_ratio']:.2f})"
    )
    reasons.append(f"in-crop posture stability={settled_frac:.2f}")

    lead_trim = float(time_s[crop_start_idx] - time_s[0])
    tail_trim = float(time_s[-1] - time_s[crop_end_idx])
    if lead_trim >= 0.5 or tail_trim >= 0.5:
        reasons.append(f"trimmed {lead_trim:.2f}s lead and {tail_trim:.2f}s tail")
    if len(runs) > 1:
        reasons.append(f"selected 1 of {len(runs)} settled cycle runs (separated by >{max_rest_s:.1f}s rest or posture shift)")
    if trimmed_edges:
        reasons.append(f"trimmed {len(trimmed_edges)} outlier edge cycle(s): {', '.join(trimmed_edges)}")

    return {
        "applied": True,
        "fallback": None,
        "start_idx": int(crop_start_idx),
        "end_idx": int(crop_end_idx),
        "start_s": round(float(time_s[crop_start_idx]), 3),
        "end_s": round(float(time_s[crop_end_idx]), 3),
        "full_duration_s": round(duration_s, 3),
        "trimmed_lead_s": round(lead_trim, 3),
        "trimmed_tail_s": round(tail_trim, 3),
        "confidence": conf_tier,
        "confidence_score": conf_score,
        "reasons": reasons,
        "diagnostics": {
            "settled_segments_s": [
                [round(float(time_s[a]), 2), round(float(time_s[b]), 2)] for a, b in settled_segs
            ],
            "thresholds": {
                "hip_dev": round(hip_thr, 3),
                "sh_dev": round(sh_thr, 3),
                "torso_dev": round(torso_thr, 3),
                "body_speed": round(spd_thr, 3),
                "max_rest_s": round(max_rest_s, 2),
            },
            "candidate_cycles": len(all_cycles),
            "runs_found": len(runs),
            "selected_run_cycles": len(best_run),
            "trimmed_edge_cycles": trimmed_edges,
            "mean_sig_vis_in_crop": round(mean_sig_vis, 3),
            "settled_frac_in_crop": round(settled_frac, 3),
            "regularity": round(regularity, 3),
            "rom_iqr_ratio": round(final_stats["rom_iqr_ratio"], 3),
            "dur_iqr_ratio": round(final_stats["dur_iqr_ratio"], 3),
            "band_spread": round(final_stats["band_spread"], 3),
        },
    }
