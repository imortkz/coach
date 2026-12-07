#!/usr/bin/env python3
"""Offline MediaPipe Pose (Full) analysis for GymCoach video form-check research.

Runs MediaPipe PoseLandmarker (full model) at native FPS on every frame, exports
per-frame landmarks CSV, runs a configurable rep-counting state machine, computes
VBT metrics (concentric/eccentric ms, peak/mean velocity, sticking points,
velocity loss %), estimates static landmark jitter vs concentric HF residual
(tremor vs noise), and saves a JSON report + PNG diagnostic plot.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Configure matplotlib cache before importing matplotlib/mediapipe to avoid
# slow font-cache rebuilds in sandboxed or ephemeral environments.
_BENCH_ROOT = Path(__file__).resolve().parent.parent
_MPL_CACHE = _BENCH_ROOT / "out" / ".mplcache"
_MPL_CACHE.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(_MPL_CACHE))

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mediapipe as mp
import numpy as np
import pandas as pd
from mediapipe.tasks.python import BaseOptions, vision

from active_set import detect_active_set

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_full/float16/latest/pose_landmarker_full.task"
)
DEFAULT_MODEL_PATH = _BENCH_ROOT / "models" / "pose_landmarker_full.task"

LANDMARK_NAMES = [lm.name.lower() for lm in vision.PoseLandmark]
LM = {lm.name.lower(): int(lm.value) for lm in vision.PoseLandmark}


@dataclass(frozen=True)
class ExerciseSpec:
    name: str
    signal: str  # elbow_angle | knee_angle | hip_angle | ankle_angle | knee_spread | wrist_y | hip_y | shoulder_y | ankle_y | heel_y | wrist_pca | shoulder_pca
    tracked_joint: str  # wrist | elbow | shoulder | hip | knee | ankle | heel
    concentric_dir: int  # +1 if concentric increases signal, -1 if concentric decreases signal
    min_abs_rom: float  # minimum physical amplitude in signal units (deg or torso-lengths)


EXERCISES: dict[str, ExerciseSpec] = {
    "auto": ExerciseSpec("auto", "auto", "wrist", 1, 0.15),
    "chest_press": ExerciseSpec("chest_press", "wrist_y", "wrist", 1, 0.18),
    "machine_chest_press": ExerciseSpec("machine_chest_press", "wrist_y", "wrist", 1, 0.18),
    "bench_press": ExerciseSpec("bench_press", "wrist_y", "wrist", 1, 0.20),
    "incline_press": ExerciseSpec("incline_press", "wrist_y", "wrist", 1, 0.20),
    "shoulder_press": ExerciseSpec("shoulder_press", "wrist_y", "wrist", 1, 0.25),
    "overhead_press": ExerciseSpec("overhead_press", "wrist_y", "wrist", 1, 0.25),
    "lat_pulldown": ExerciseSpec("lat_pulldown", "wrist_y", "wrist", -1, 0.25),
    "pull_up": ExerciseSpec("pull_up", "shoulder_y", "shoulder", 1, 0.20),
    "cable_row": ExerciseSpec("cable_row", "elbow_angle", "elbow", -1, 18.0),
    "seated_row": ExerciseSpec("seated_row", "elbow_angle", "elbow", -1, 18.0),
    "barbell_row": ExerciseSpec("barbell_row", "wrist_y", "wrist", 1, 0.18),
    "squat": ExerciseSpec("squat", "hip_y", "hip", 1, 0.22),
    "leg_press": ExerciseSpec("leg_press", "knee_angle", "knee", 1, 22.0),
    "hack_squat": ExerciseSpec("hack_squat", "knee_angle", "hip", 1, 22.0),
    "calf_raise": ExerciseSpec("calf_raise", "heel_y", "heel", 1, 0.08),
    "deadlift": ExerciseSpec("deadlift", "hip_y", "hip", 1, 0.20),
    "rdl": ExerciseSpec("rdl", "hip_angle", "shoulder", 1, 20.0),
    "leg_extension": ExerciseSpec("leg_extension", "knee_angle", "ankle", 1, 22.0),
    "leg_curl": ExerciseSpec("leg_curl", "knee_angle", "ankle", -1, 22.0),
    "hip_adduction": ExerciseSpec("hip_adduction", "knee_spread", "knee", -1, 0.15),
    "hip_abduction": ExerciseSpec("hip_abduction", "knee_spread", "knee", 1, 0.15),
    "curl": ExerciseSpec("curl", "wrist_y", "wrist", 1, 0.22),
    "bicep_curl": ExerciseSpec("bicep_curl", "wrist_y", "wrist", 1, 0.22),
    "cable_curl": ExerciseSpec("cable_curl", "wrist_y", "wrist", 1, 0.22),
    "lateral_raise": ExerciseSpec("lateral_raise", "wrist_y", "wrist", 1, 0.22),
    "tricep_pushdown": ExerciseSpec("tricep_pushdown", "elbow_angle", "wrist", 1, 22.0),
    "dips": ExerciseSpec("dips", "shoulder_y", "shoulder", 1, 0.18),
}


def ensure_model(model_path: Path) -> Path:
    if model_path.exists() and model_path.stat().st_size > 1_000_000:
        return model_path
    model_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading MediaPipe Pose Full model to {model_path}...", file=sys.stderr)
    urllib.request.urlretrieve(MODEL_URL, model_path)
    return model_path


def savgol_smooth(y: np.ndarray, window: int, polyorder: int = 2) -> np.ndarray:
    """Zero-phase Savitzky-Golay filter implemented in pure NumPy."""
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
    # Center row of pseudo-inverse gives smoothing weights
    pinv = np.linalg.pinv(A)
    coeffs = pinv[0]
    padded = np.pad(y, (half, half), mode="edge")
    return np.convolve(padded, coeffs[::-1], mode="valid")


def interp_nan(arr: np.ndarray) -> np.ndarray:
    out = arr.astype(np.float64).copy()
    mask = np.isfinite(out)
    if not np.any(mask):
        return np.zeros_like(out)
    if np.all(mask):
        return out
    idx = np.arange(len(out))
    out[~mask] = np.interp(idx[~mask], idx[mask], out[mask])
    return out


def compute_angle_deg(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Compute angle ABC in degrees for arrays of shape (N, 2)."""
    ba = a - b
    bc = c - b
    na = np.linalg.norm(ba, axis=1)
    nc = np.linalg.norm(bc, axis=1)
    denom = np.maximum(na * nc, 1e-8)
    cos_ang = np.clip(np.sum(ba * bc, axis=1) / denom, -1.0, 1.0)
    ang = np.degrees(np.arccos(cos_ang))
    invalid = (na < 1e-6) | (nc < 1e-6) | ~np.isfinite(a[:, 0]) | ~np.isfinite(b[:, 0]) | ~np.isfinite(c[:, 0])
    ang[invalid] = np.nan
    return ang


def extract_landmarks(
    video_path: Path,
    model_path: Path,
    start_s: float | None = None,
    end_s: float | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 0 or not math.isfinite(fps):
        fps = 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration_s = total_frames / fps if total_frames > 0 else 0.0

    start_frame = int(round(start_s * fps)) if start_s is not None else 0
    end_frame = int(round(end_s * fps)) if end_s is not None else (total_frames if total_frames > 0 else 10**9)

    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.45,
        min_pose_presence_confidence=0.45,
        min_tracking_confidence=0.45,
    )

    rows: list[dict[str, Any]] = []
    person_lumas: list[float] = []
    bg_lumas: list[float] = []
    bg_p85_lumas: list[float] = []
    bbox_list: list[tuple[float, float, float, float]] = []

    frame_idx = 0
    last_ts_ms = -1

    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        while True:
            ok, frame_bgr = cap.read()
            if not ok:
                break
            if frame_idx < start_frame:
                frame_idx += 1
                continue
            if frame_idx > end_frame:
                break

            time_s = frame_idx / fps
            ts_ms = int(round(time_s * 1000.0))
            if ts_ms <= last_ts_ms:
                ts_ms = last_ts_ms + 1
            last_ts_ms = ts_ms

            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
            res = landmarker.detect_for_video(mp_img, ts_ms)

            row: dict[str, Any] = {
                "frame": frame_idx,
                "time_s": round(time_s, 4),
                "pose_detected": 0,
                "mean_visibility": 0.0,
            }

            if res.pose_landmarks and len(res.pose_landmarks) > 0:
                lms = res.pose_landmarks[0]
                row["pose_detected"] = 1
                vis_vals = []
                xs_vis = []
                ys_vis = []
                for idx_lm, name in enumerate(LANDMARK_NAMES):
                    lm = lms[idx_lm]
                    vis = float(lm.visibility if lm.visibility is not None else 0.0)
                    row[f"{name}_x"] = float(lm.x)
                    row[f"{name}_y"] = float(lm.y)
                    row[f"{name}_z"] = float(lm.z)
                    row[f"{name}_vis"] = vis
                    vis_vals.append(vis)
                    if vis >= 0.5 and 0.0 <= lm.x <= 1.0 and 0.0 <= lm.y <= 1.0:
                        xs_vis.append(float(lm.x))
                        ys_vis.append(float(lm.y))
                row["mean_visibility"] = float(np.mean(vis_vals)) if vis_vals else 0.0

                if len(xs_vis) >= 6:
                    x0, x1 = max(0.0, min(xs_vis)), min(1.0, max(xs_vis))
                    y0, y1 = max(0.0, min(ys_vis)), min(1.0, max(ys_vis))
                    bbox_list.append((x0, y0, x1, y1))

                    # Sample luminance every 10th frame for backlight check
                    if frame_idx % 10 == 0 and x1 > x0 + 0.05 and y1 > y0 + 0.05:
                        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
                        px0, px1 = int(x0 * width), int(x1 * width)
                        py0, py1 = int(y0 * height), int(y1 * height)
                        person_crop = gray[py0:py1, px0:px1]
                        if person_crop.size > 0:
                            p_luma = float(np.mean(person_crop))
                            mask = np.ones_like(gray, dtype=bool)
                            mask[py0:py1, px0:px1] = False
                            b_luma = float(np.mean(gray[mask])) if np.any(mask) else p_luma
                            b_p85 = float(np.percentile(gray[mask], 85)) if np.any(mask) else p_luma
                            person_lumas.append(p_luma)
                            bg_lumas.append(b_luma)
                            bg_p85_lumas.append(b_p85)
            else:
                for name in LANDMARK_NAMES:
                    row[f"{name}_x"] = np.nan
                    row[f"{name}_y"] = np.nan
                    row[f"{name}_z"] = np.nan
                    row[f"{name}_vis"] = 0.0

            rows.append(row)
            frame_idx += 1

    cap.release()
    df = pd.DataFrame(rows)

    person_luma_mean = float(np.mean(person_lumas)) if person_lumas else None
    bg_luma_mean = float(np.mean(bg_lumas)) if bg_lumas else None
    bg_luma_p85 = float(np.mean(bg_p85_lumas)) if bg_p85_lumas else None
    backlight_warning = False
    if person_luma_mean is not None and bg_luma_p85 is not None:
        # Use 85th-percentile background luma so dark gym floor doesn't hide bright windows
        backlight_warning = (person_luma_mean < 75.0 and bg_luma_p85 > 175.0) or (
            person_luma_mean < 90.0 and (bg_luma_p85 - person_luma_mean) > 105.0
        )

    agg_bbox = None
    if bbox_list:
        arr = np.array(bbox_list)
        agg_bbox = [
            round(float(np.percentile(arr[:, 0], 5)), 4),
            round(float(np.percentile(arr[:, 1], 5)), 4),
            round(float(np.percentile(arr[:, 2], 95)), 4),
            round(float(np.percentile(arr[:, 3], 95)), 4),
        ]

    meta = {
        "file": video_path.name,
        "path": str(video_path.resolve()),
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "total_frames_video": total_frames,
        "analyzed_frames": len(df),
        "duration_s": round(duration_s, 3),
        "analyzed_start_s": round(float(df["time_s"].iloc[0]), 3) if len(df) else 0.0,
        "analyzed_end_s": round(float(df["time_s"].iloc[-1]), 3) if len(df) else 0.0,
        "pose_detected_ratio": round(float(df["pose_detected"].mean()), 4) if len(df) else 0.0,
        "mean_visibility_all": round(float(df["mean_visibility"].mean()), 4) if len(df) else 0.0,
        "person_luma_mean": round(person_luma_mean, 1) if person_luma_mean is not None else None,
        "bg_luma_mean": round(bg_luma_mean, 1) if bg_luma_mean is not None else None,
        "bg_luma_p85": round(bg_luma_p85, 1) if bg_luma_p85 is not None else None,
        "backlight_warning": bool(backlight_warning),
        "person_bbox_norm": agg_bbox,
    }
    return df, meta


def get_joint_px(df: pd.DataFrame, joint_name: str, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """Return pixel coordinates (N, 2) and visibility (N,) for a landmark."""
    x = df[f"{joint_name}_x"].to_numpy(dtype=np.float64) * width
    y = df[f"{joint_name}_y"].to_numpy(dtype=np.float64) * height
    vis = df[f"{joint_name}_vis"].to_numpy(dtype=np.float64)
    return np.stack([x, y], axis=1), vis


def estimate_torso_and_angle(df: pd.DataFrame, width: int, height: int) -> dict[str, Any]:
    ls, ls_v = get_joint_px(df, "left_shoulder", width, height)
    rs, rs_v = get_joint_px(df, "right_shoulder", width, height)
    lh, lh_v = get_joint_px(df, "left_hip", width, height)
    rh, rh_v = get_joint_px(df, "right_hip", width, height)

    valid_s = (ls_v >= 0.5) & (rs_v >= 0.5)
    valid_h = (lh_v >= 0.5) & (rh_v >= 0.5)
    valid_both = valid_s & valid_h

    mid_s = 0.5 * (ls + rs)
    mid_h = 0.5 * (lh + rh)

    torso_lens = []
    if np.any(valid_both):
        torso_lens = np.linalg.norm(mid_s[valid_both] - mid_h[valid_both], axis=1)
    else:
        # Fallback to whichever single side is visible
        for s_pt, s_v, h_pt, h_v in ((ls, ls_v, lh, lh_v), (rs, rs_v, rh, rh_v)):
            m = (s_v >= 0.4) & (h_v >= 0.4)
            if np.any(m):
                torso_lens = np.linalg.norm(s_pt[m] - h_pt[m], axis=1)
                break

    torso_px = float(np.median(torso_lens)) if len(torso_lens) > 0 else float(0.28 * height)
    if not math.isfinite(torso_px) or torso_px < 20.0:
        torso_px = float(0.28 * height)

    camera_angle = "unknown"
    shoulder_torso_ratio = None
    if np.sum(valid_both) >= 10:
        shoulder_dx = np.abs(ls[valid_both, 0] - rs[valid_both, 0])
        ratio = float(np.median(shoulder_dx / np.maximum(np.linalg.norm(mid_s[valid_both] - mid_h[valid_both], axis=1), 1.0)))
        shoulder_torso_ratio = round(ratio, 3)
        # Facing away from camera: left_shoulder appears on viewer's left (x < right_shoulder_x)
        facing_away = float(np.median(ls[valid_both, 0] - rs[valid_both, 0])) < 0.0
        if ratio >= 0.55:
            camera_angle = "back" if facing_away else "front"
        elif ratio >= 0.24:
            camera_angle = "diagonal_45"
        else:
            camera_angle = "side_90"

    return {
        "torso_length_px": round(torso_px, 2),
        "torso_length_norm_h": round(torso_px / max(height, 1), 4),
        "shoulder_torso_ratio": shoulder_torso_ratio,
        "camera_angle": camera_angle,
    }


def choose_side(df: pd.DataFrame, joint_base: str, side_arg: str) -> str:
    if side_arg in ("left", "right", "both"):
        return side_arg
    lv = float(df[f"left_{joint_base}_vis"].mean())
    rv = float(df[f"right_{joint_base}_vis"].mean())
    if lv >= 0.65 and rv >= 0.65 and abs(lv - rv) <= 0.15:
        return "both"
    return "left" if lv >= rv else "right"


def get_side_point(
    df: pd.DataFrame, joint_base: str, side: str, width: int, height: int
) -> tuple[np.ndarray, np.ndarray]:
    lp, lv = get_joint_px(df, f"left_{joint_base}", width, height)
    rp, rv = get_joint_px(df, f"right_{joint_base}", width, height)
    if side == "left":
        return lp, lv
    if side == "right":
        return rp, rv
    # Weighted average when both are visible, otherwise fallback to visible side
    pts = np.full_like(lp, np.nan)
    vis = np.maximum(lv, rv)
    both = (lv >= 0.4) & (rv >= 0.4)
    only_l = (lv >= 0.4) & (rv < 0.4)
    only_r = (rv >= 0.4) & (lv < 0.4)
    w_sum = np.maximum(lv[both] + rv[both], 1e-6)
    pts[both] = (lp[both] * lv[both, None] + rp[both] * rv[both, None]) / w_sum[:, None]
    pts[only_l] = lp[only_l]
    pts[only_r] = rp[only_r]
    # Where neither >= 0.4, use higher visibility if finite
    neither = ~both & ~only_l & ~only_r
    use_l = neither & (lv >= rv) & np.isfinite(lp[:, 0])
    use_r = neither & (rv > lv) & np.isfinite(rp[:, 0])
    pts[use_l] = lp[use_l]
    pts[use_r] = rp[use_r]
    return pts, vis


def build_signal(
    df: pd.DataFrame,
    signal_name: str,
    side: str,
    width: int,
    height: int,
    torso_px: float,
) -> tuple[np.ndarray, np.ndarray, str, np.ndarray]:
    """Build primary 1D signal, its visibility mask, unit label, and tracked point (px)."""
    if signal_name == "elbow_angle":
        s_pt, s_v = get_side_point(df, "shoulder", side, width, height)
        e_pt, e_v = get_side_point(df, "elbow", side, width, height)
        w_pt, w_v = get_side_point(df, "wrist", side, width, height)
        sig = compute_angle_deg(s_pt, e_pt, w_pt)
        vis = np.minimum(np.minimum(s_v, e_v), w_v)
        return sig, vis, "deg", w_pt
    if signal_name == "knee_angle":
        h_pt, h_v = get_side_point(df, "hip", side, width, height)
        k_pt, k_v = get_side_point(df, "knee", side, width, height)
        a_pt, a_v = get_side_point(df, "ankle", side, width, height)
        sig = compute_angle_deg(h_pt, k_pt, a_pt)
        vis = np.minimum(np.minimum(h_v, k_v), a_v)
        return sig, vis, "deg", a_pt
    if signal_name == "hip_angle":
        s_pt, s_v = get_side_point(df, "shoulder", side, width, height)
        h_pt, h_v = get_side_point(df, "hip", side, width, height)
        k_pt, k_v = get_side_point(df, "knee", side, width, height)
        sig = compute_angle_deg(s_pt, h_pt, k_pt)
        vis = np.minimum(np.minimum(s_v, h_v), k_v)
        return sig, vis, "deg", s_pt
    if signal_name == "ankle_angle":
        k_pt, k_v = get_side_point(df, "knee", side, width, height)
        a_pt, a_v = get_side_point(df, "ankle", side, width, height)
        f_pt, f_v = get_side_point(df, "foot_index", side, width, height)
        sig = compute_angle_deg(k_pt, a_pt, f_pt)
        vis = np.minimum(np.minimum(k_v, a_v), f_v)
        return sig, vis, "deg", a_pt
    if signal_name == "knee_spread":
        lk, lkv = get_joint_px(df, "left_knee", width, height)
        rk, rkv = get_joint_px(df, "right_knee", width, height)
        sig = np.abs(lk[:, 0] - rk[:, 0]) / torso_px
        vis = np.minimum(lkv, rkv)
        pt = 0.5 * (lk + rk)
        return sig, vis, "torso_len", lk if float(np.mean(lkv)) >= float(np.mean(rkv)) else rk
    if signal_name.endswith("_y"):
        joint = signal_name[:-2]
        pt, vis = get_side_point(df, joint, side, width, height)
        # Inverted Y in torso-length units so higher in frame = larger value
        sig = (height - pt[:, 1]) / torso_px
        return sig, vis, "torso_len", pt
    if signal_name.endswith("_pca"):
        joint = signal_name[:-4]
        pt, vis = get_side_point(df, joint, side, width, height)
        valid = np.isfinite(pt[:, 0]) & (vis >= 0.4)
        if np.sum(valid) < 10:
            sig = (height - pt[:, 1]) / torso_px
            return sig, vis, "torso_len", pt
        # Fit PCA on middle 60% to avoid walk-in dominating principal axis
        n = len(pt)
        mid_mask = valid.copy()
        mid_mask[: int(0.2 * n)] = False
        mid_mask[int(0.8 * n) :] = False
        fit_mask = mid_mask if np.sum(mid_mask) >= 15 else valid
        mean_pt = np.mean(pt[fit_mask], axis=0)
        centered = pt[fit_mask] - mean_pt
        cov = np.cov(centered.T)
        vals, vecs = np.linalg.eigh(cov)
        axis = vecs[:, np.argmax(vals)]
        # Orient axis upward (negative y in image coords) if primarily vertical
        if abs(axis[1]) >= abs(axis[0]) and axis[1] > 0:
            axis = -axis
        proj = ((pt - mean_pt) @ axis) / torso_px
        return proj, vis, "torso_len", pt
    raise ValueError(f"Unsupported signal: {signal_name}")


def auto_select_signal(
    df: pd.DataFrame, width: int, height: int, torso_px: float, fps: float
) -> tuple[str, str, int, float]:
    """Select the cleanest periodic exercise signal when --exercise auto is used."""
    candidates = [
        ("wrist_y", "wrist", 1, 0.18),
        ("elbow_angle", "wrist", 1, 20.0),
        ("hip_y", "hip", 1, 0.20),
        ("knee_angle", "knee", 1, 22.0),
        ("knee_spread", "knee", -1, 0.15),
        ("heel_y", "heel", 1, 0.08),
        ("wrist_pca", "wrist", 1, 0.18),
    ]
    n = len(df)
    m0, m1 = int(0.20 * n), int(0.80 * n)
    best_score = -1.0
    best = candidates[0]
    for sig_name, joint, cdir, min_rom in candidates:
        side = choose_side(df, joint, "auto")
        sig_raw, vis, unit, _ = build_signal(df, sig_name, side, width, height, torso_px)
        mid_vis = float(np.mean(vis[m0:m1])) if m1 > m0 else float(np.mean(vis))
        if mid_vis < 0.35:
            continue
        sig_clean = savgol_smooth(interp_nan(sig_raw), max(5, int(round(fps * 0.25)) | 1))
        seg = sig_clean[m0:m1] if (m1 - m0) >= 20 else sig_clean
        p95, p5 = np.percentile(seg, [95, 5])
        rng = float(p95 - p5)
        if rng < min_rom:
            continue
        detrend = seg - np.median(seg)
        crossings = int(np.sum(np.diff(np.signbit(detrend))))
        rep_bonus = min(crossings / 6.0, 2.5)
        score = mid_vis * min(rng / min_rom, 4.0) * (0.5 + rep_bonus)
        if score > best_score:
            best_score = score
            best = (sig_name, joint, cdir, min_rom)
    return best


def detect_reps_state_machine(
    sig_conc: np.ndarray,
    time_s: np.ndarray,
    fps: float,
    min_abs_rom: float,
) -> list[dict[str, Any]]:
    """Hysteresis state machine to detect bottom -> top -> bottom rep cycles.

    `sig_conc` is already oriented so concentric increases from trough to peak.
    """
    n = len(sig_conc)
    if n < int(fps * 0.8):
        return []

    # Estimate working range robustly using sliding-window ranges (avoids walk-in distortion)
    win = min(n, max(int(round(fps * 6.0)), 30))
    local_ranges = []
    step = max(1, win // 4)
    for i in range(0, max(1, n - win + 1), step):
        seg = sig_conc[i : i + win]
        local_ranges.append(float(np.percentile(seg, 95) - np.percentile(seg, 5)))
    working_range = float(np.percentile(local_ranges, 75)) if local_ranges else float(
        np.percentile(sig_conc, 95) - np.percentile(sig_conc, 5)
    )
    hyst = max(0.22 * working_range, 0.55 * min_abs_rom)

    # Find alternating significant troughs and peaks via hysteresis
    extrema: list[tuple[str, int, float]] = []  # ("min"|"max", idx, val)
    state = "INIT"
    run_min_val = float(sig_conc[0])
    run_min_idx = 0
    run_max_val = float(sig_conc[0])
    run_max_idx = 0

    for i in range(1, n):
        v = float(sig_conc[i])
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

    # Finalize trailing extremum so the last rep is captured cleanly
    if state == "FALLING" and run_min_idx > (extrema[-1][1] if extrema else 0):
        extrema.append(("min", run_min_idx, run_min_val))
    elif state == "RISING" and run_max_idx > (extrema[-1][1] if extrema else 0):
        if extrema and extrema[-1][0] == "min" and (run_max_val - extrema[-1][2]) >= min_abs_rom:
            extrema.append(("max", run_max_idx, run_max_val))

    # Build candidate reps from (min -> max -> min) triples
    candidates: list[dict[str, Any]] = []
    for k in range(len(extrema) - 1):
        if extrema[k][0] == "min" and extrema[k + 1][0] == "max":
            b_idx, b_val = extrema[k][1], extrema[k][2]
            t_idx, t_val = extrema[k + 1][1], extrema[k + 1][2]
            if k + 2 < len(extrema) and extrema[k + 2][0] == "min":
                e_idx, e_val = extrema[k + 2][1], extrema[k + 2][2]
            else:
                # Rep ends at peak (clip cut off before eccentric finished)
                e_idx, e_val = min(n - 1, t_idx + max(1, t_idx - b_idx)), float(sig_conc[-1])

            rom_up = t_val - b_val
            rom_down = t_val - e_val
            dur_up = float(time_s[t_idx] - time_s[b_idx])
            dur_tot = float(time_s[e_idx] - time_s[b_idx])

            if rom_up >= min_abs_rom and dur_up >= 0.25 and dur_tot >= 0.45:
                candidates.append(
                    {
                        "raw_bottom_frame": b_idx,
                        "raw_top_frame": t_idx,
                        "raw_end_frame": e_idx,
                        "rom_up": rom_up,
                        "rom_down": rom_down,
                        "bottom_val": b_val,
                        "top_val": t_val,
                        "end_val": e_val,
                    }
                )

    if len(candidates) >= 3:
        med_rom = float(np.median([c["rom_up"] for c in candidates]))
        # Filter tiny noise cycles (< 38% of typical rep ROM)
        candidates = [c for c in candidates if c["rom_up"] >= 0.38 * med_rom]

    return candidates


def _recompute_bbox_norm(df: pd.DataFrame) -> list[float] | None:
    """Recompute 5th/95th-percentile normalized athlete bbox on a cropped DataFrame."""
    bbox_list: list[tuple[float, float, float, float]] = []
    x_cols = [f"{name}_x" for name in LANDMARK_NAMES]
    y_cols = [f"{name}_y" for name in LANDMARK_NAMES]
    v_cols = [f"{name}_vis" for name in LANDMARK_NAMES]
    xs_mat = df[x_cols].to_numpy(dtype=np.float64)
    ys_mat = df[y_cols].to_numpy(dtype=np.float64)
    vs_mat = df[v_cols].to_numpy(dtype=np.float64)
    det = df["pose_detected"].to_numpy() == 1
    for i in range(len(df)):
        if not det[i]:
            continue
        m = (vs_mat[i] >= 0.5) & (xs_mat[i] >= 0.0) & (xs_mat[i] <= 1.0) & (ys_mat[i] >= 0.0) & (ys_mat[i] <= 1.0)
        if int(np.sum(m)) >= 6:
            bbox_list.append(
                (
                    max(0.0, float(np.min(xs_mat[i, m]))),
                    max(0.0, float(np.min(ys_mat[i, m]))),
                    min(1.0, float(np.max(xs_mat[i, m]))),
                    min(1.0, float(np.max(ys_mat[i, m]))),
                )
            )
    if not bbox_list:
        return None
    arr = np.array(bbox_list)
    return [
        round(float(np.percentile(arr[:, 0], 5)), 4),
        round(float(np.percentile(arr[:, 1], 5)), 4),
        round(float(np.percentile(arr[:, 2], 95)), 4),
        round(float(np.percentile(arr[:, 3], 95)), 4),
    ]


def analyze_pose(
    video_path: Path,
    exercise: str,
    out_dir: Path,
    model_path: Path,
    start_s: float | None = None,
    end_s: float | None = None,
    signal_override: str | None = None,
    concentric_dir_override: int | None = None,
    side_arg: str = "auto",
    auto_crop: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    df, meta = extract_landmarks(video_path, model_path, start_s=start_s, end_s=end_s)

    stem = video_path.stem
    csv_path = out_dir / f"{stem}_landmarks.csv"

    if len(df) < 5 or meta["pose_detected_ratio"] < 0.05:
        df.to_csv(csv_path, index=False)
        report = {
            "video": meta,
            "exercise": exercise,
            "error": "Insufficient pose detections for analysis",
            "telemetry": {"detected_reps": 0},
            "reps": [],
        }
        (out_dir / f"{stem}_pose.json").write_text(json.dumps(report, indent=2) + "\n")
        return report

    fps = meta["fps"]
    width = meta["width"]
    height = meta["height"]

    ex_key = exercise.lower().strip()
    if ex_key not in EXERCISES:
        raise ValueError(f"Unknown exercise '{exercise}'. Choose from: {sorted(EXERCISES.keys())}")
    spec = EXERCISES[ex_key]

    crop_info: dict[str, Any] | None = None
    if auto_crop:
        geom_full = estimate_torso_and_angle(df, width, height)
        torso_full = geom_full["torso_length_px"]
        if spec.signal == "auto" and signal_override is None:
            sig_name_full, tracked_joint_full, conc_dir_full, min_rom_full = auto_select_signal(
                df, width, height, torso_full, fps
            )
        else:
            sig_name_full = signal_override or spec.signal
            tracked_joint_full = spec.tracked_joint
            conc_dir_full = (
                concentric_dir_override if concentric_dir_override is not None else spec.concentric_dir
            )
            min_rom_full = spec.min_abs_rom

        side_full = choose_side(df, tracked_joint_full, side_arg)
        sig_raw_full, sig_vis_full, _, _ = build_signal(
            df, sig_name_full, side_full, width, height, torso_full
        )
        smooth_win_full = max(5, int(round(fps * 0.24)) | 1)
        sig_conc_full = savgol_smooth(interp_nan(sig_raw_full), smooth_win_full, polyorder=2) * float(
            conc_dir_full
        )

        crop_info = detect_active_set(
            df=df,
            sig_conc=sig_conc_full,
            sig_vis=sig_vis_full,
            width=width,
            height=height,
            fps=fps,
            torso_px=torso_full,
            min_abs_rom=min_rom_full,
        )
        c_start = int(crop_info["start_idx"])
        c_end = int(crop_info["end_idx"])
        if crop_info.get("applied") and c_end > c_start:
            df = df.iloc[c_start : c_end + 1].reset_index(drop=True)
            meta = dict(meta)
            meta["analyzed_frames"] = len(df)
            meta["analyzed_start_s"] = round(float(df["time_s"].iloc[0]), 3)
            meta["analyzed_end_s"] = round(float(df["time_s"].iloc[-1]), 3)
            meta["pose_detected_ratio"] = round(float(df["pose_detected"].mean()), 4)
            meta["mean_visibility_all"] = round(float(df["mean_visibility"].mean()), 4)
            new_bbox = _recompute_bbox_norm(df)
            if new_bbox is not None:
                meta["person_bbox_norm"] = new_bbox

    df.to_csv(csv_path, index=False)

    time_s = df["time_s"].to_numpy(dtype=np.float64)
    frames = df["frame"].to_numpy(dtype=int)

    geom = estimate_torso_and_angle(df, width, height)
    torso_px = geom["torso_length_px"]

    if spec.signal == "auto" and signal_override is None:
        sig_name, tracked_joint, conc_dir, min_abs_rom = auto_select_signal(
            df, width, height, torso_px, fps
        )
    else:
        sig_name = signal_override or spec.signal
        tracked_joint = spec.tracked_joint
        conc_dir = concentric_dir_override if concentric_dir_override is not None else spec.concentric_dir
        min_abs_rom = spec.min_abs_rom

    side = choose_side(df, tracked_joint, side_arg)
    sig_raw, sig_vis, sig_unit, tracked_pt_px = build_signal(
        df, sig_name, side, width, height, torso_px
    )

    # Also grab explicit tracked point if different from signal's default point
    tracked_pt_px, tracked_vis = get_side_point(df, tracked_joint, side, width, height)

    # Interpolate short gaps and smooth
    smooth_win = max(5, int(round(fps * 0.24)) | 1)
    sig_interp = interp_nan(sig_raw)
    sig_smooth = savgol_smooth(sig_interp, smooth_win, polyorder=2)
    sig_conc = sig_smooth * float(conc_dir)

    pt_x_interp = interp_nan(tracked_pt_px[:, 0])
    pt_y_interp = interp_nan(tracked_pt_px[:, 1])
    pt_x_smooth = savgol_smooth(pt_x_interp, smooth_win, polyorder=2)
    pt_y_smooth = savgol_smooth(pt_y_interp, smooth_win, polyorder=2)

    dt = np.gradient(time_s)
    dt = np.where(dt <= 1e-6, 1.0 / fps, dt)

    vx_px = np.gradient(pt_x_smooth) / dt
    vy_px = np.gradient(pt_y_smooth) / dt
    speed_torso_s = np.hypot(vx_px, vy_px) / torso_px
    sig_vel = np.gradient(sig_conc) / dt

    # High-pass residual for jitter & tremor analysis (remove < ~3 Hz voluntary motion)
    hp_win = max(5, int(round(fps * 0.30)) | 1)
    pt_x_lp = savgol_smooth(pt_x_interp, hp_win, polyorder=2)
    pt_y_lp = savgol_smooth(pt_y_interp, hp_win, polyorder=2)
    res_x = pt_x_interp - pt_x_lp
    res_y = pt_y_interp - pt_y_lp
    res_mag_px = np.hypot(res_x, res_y)

    # Static jitter baseline: frames where tracked landmark is visible and nearly stationary
    valid_mask = (df["pose_detected"].to_numpy() == 1) & (tracked_vis >= 0.5) & np.isfinite(tracked_pt_px[:, 0])
    static_source = "low_speed_segments"
    if np.sum(valid_mask) >= 15:
        v_valid = speed_torso_s[valid_mask]
        v_thresh = max(float(np.percentile(v_valid, 20)), 0.08)
        static_mask = valid_mask & (speed_torso_s <= v_thresh)
        if np.sum(static_mask) < 10:
            static_source = "quietest_20pct"
            v_thresh = float(np.percentile(v_valid, 20))
            static_mask = valid_mask & (speed_torso_s <= v_thresh)
    else:
        static_source = "insufficient_valid_frames"
        static_mask = valid_mask

    if np.sum(static_mask) >= 5:
        # 2D radial std = sqrt(var(dx) + var(dy))
        static_jitter_px = float(np.sqrt(np.var(res_x[static_mask]) + np.var(res_y[static_mask])))
        static_jitter_norm = float(
            np.sqrt(
                np.var(res_x[static_mask] / max(width, 1))
                + np.var(res_y[static_mask] / max(height, 1))
            )
        )
        static_jitter_torso_pct = float(static_jitter_px / torso_px * 100.0)
    else:
        static_jitter_px = None
        static_jitter_norm = None
        static_jitter_torso_pct = None

    # Detect reps
    raw_reps = detect_reps_state_machine(sig_conc, time_s, fps, min_abs_rom=min_abs_rom)

    # Build per-rep directional velocity & refined phase boundaries
    rep_records: list[dict[str, Any]] = []
    conc_vel_series = np.zeros_like(sig_vel)

    # First pass: compute rep directional velocities and typical peak velocity
    prelim_peaks: list[float] = []
    rep_vel_arrays: list[tuple[np.ndarray, int, int, int]] = []

    for r in raw_reps:
        b = r["raw_bottom_frame"]
        t = r["raw_top_frame"]
        e = r["raw_end_frame"]

        # Tracked point displacement vector from bottom to top of this rep
        disp = np.array([pt_x_smooth[t] - pt_x_smooth[b], pt_y_smooth[t] - pt_y_smooth[b]])
        disp_norm = float(np.linalg.norm(disp))
        if disp_norm > 2.0:
            u_dir = disp / disp_norm
            v_dir_torso = (vx_px * u_dir[0] + vy_px * u_dir[1]) / torso_px
        else:
            # Fallback to normalized signal velocity if point displacement is tiny
            v_dir_torso = sig_vel / max(r["rom_up"], 1e-6)

        # Trim stationary pause at bottom/top to get true concentric movement window
        seg_v = v_dir_torso[b : t + 1]
        peak_v = float(np.max(seg_v)) if len(seg_v) > 0 else 0.0
        move_thresh = 0.12 * max(peak_v, 1e-6)

        # Walk forward from bottom to first frame exceeding movement threshold
        conc_start = b
        for idx_i in range(b, t):
            if v_dir_torso[idx_i] >= move_thresh:
                conc_start = idx_i
                break
        # Walk backward from top to last frame exceeding movement threshold
        conc_end = t
        for idx_i in range(t, conc_start, -1):
            if v_dir_torso[idx_i] >= move_thresh:
                conc_end = idx_i
                break

        # Eccentric end: walk backward from raw_end to where return movement settled
        ecc_seg = -v_dir_torso[t : e + 1]
        ecc_peak = float(np.max(ecc_seg)) if len(ecc_seg) > 0 else 0.0
        ecc_thresh = 0.12 * max(ecc_peak, 1e-6)
        ecc_end = e
        for idx_i in range(e, t, -1):
            if -v_dir_torso[idx_i] >= ecc_thresh:
                ecc_end = idx_i
                break

        conc_vel_series[b : e + 1] = v_dir_torso[b : e + 1]
        prelim_peaks.append(peak_v)
        rep_vel_arrays.append((v_dir_torso, conc_start, conc_end, ecc_end))

    set_med_peak_v = float(np.median(prelim_peaks)) if prelim_peaks else 0.0

    # Symmetry delta when both sides visible
    lp_all, lv_all = get_joint_px(df, f"left_{tracked_joint}", width, height)
    rp_all, rv_all = get_joint_px(df, f"right_{tracked_joint}", width, height)
    sym_deltas: list[float] = []

    for rep_i, (r, (v_dir_torso, conc_start, conc_end, ecc_end)) in enumerate(
        zip(raw_reps, rep_vel_arrays), start=1
    ):
        b = r["raw_bottom_frame"]
        t = r["raw_top_frame"]
        e = r["raw_end_frame"]

        conc_ms = int(round((time_s[conc_end] - time_s[conc_start]) * 1000.0))
        ecc_ms = int(round((time_s[ecc_end] - time_s[t]) * 1000.0))
        if rep_i == 1:
            pause_bottom_ms = int(round((time_s[conc_start] - time_s[b]) * 1000.0))
        else:
            prev_ecc_end = rep_vel_arrays[rep_i - 2][3]
            pause_bottom_ms = max(0, int(round((time_s[conc_start] - time_s[prev_ecc_end]) * 1000.0)))

        seg_v = v_dir_torso[conc_start : conc_end + 1]
        peak_v = float(np.max(seg_v)) if len(seg_v) > 0 else 0.0
        mean_v = float(np.mean(np.maximum(seg_v, 0.0))) if len(seg_v) > 0 else 0.0

        # Sticking point detection: mid-concentric (15%..85% of ROM) where velocity
        # stays near zero (<= 15% of reference peak velocity) for > 150 ms.
        sticking_points: list[dict[str, Any]] = []
        ref_peak = max(peak_v, 0.5 * set_med_peak_v, 1e-6)
        stall_thresh = 0.15 * ref_peak
        rom_span = max(float(sig_conc[t] - sig_conc[b]), 1e-6)

        in_stall = False
        stall_start = conc_start
        for idx_i in range(conc_start, conc_end + 1):
            prog = (float(sig_conc[idx_i]) - float(sig_conc[b])) / rom_span
            is_mid = 0.15 <= prog <= 0.85
            is_slow = is_mid and (v_dir_torso[idx_i] <= stall_thresh)
            if is_slow and not in_stall:
                in_stall = True
                stall_start = idx_i
            elif (not is_slow) and in_stall:
                stall_end = idx_i - 1
                dur_ms = int(round((time_s[stall_end] - time_s[stall_start]) * 1000.0))
                if dur_ms >= 150:
                    mid_idx = (stall_start + stall_end) // 2
                    pos_pct = float(np.clip((sig_conc[mid_idx] - sig_conc[b]) / rom_span * 100.0, 0.0, 100.0))
                    sticking_points.append(
                        {
                            "start_s": round(float(time_s[stall_start]), 3),
                            "end_s": round(float(time_s[stall_end]), 3),
                            "duration_ms": dur_ms,
                            "position_pct": round(pos_pct, 1),
                            "min_velocity_torso_s": round(float(np.min(v_dir_torso[stall_start : stall_end + 1])), 3),
                        }
                    )
                in_stall = False
        if in_stall:
            stall_end = conc_end
            dur_ms = int(round((time_s[stall_end] - time_s[stall_start]) * 1000.0))
            if dur_ms >= 150:
                mid_idx = (stall_start + stall_end) // 2
                pos_pct = float(np.clip((sig_conc[mid_idx] - sig_conc[b]) / rom_span * 100.0, 0.0, 100.0))
                sticking_points.append(
                    {
                        "start_s": round(float(time_s[stall_start]), 3),
                        "end_s": round(float(time_s[stall_end]), 3),
                        "duration_ms": dur_ms,
                        "position_pct": round(pos_pct, 1),
                        "min_velocity_torso_s": round(float(np.min(v_dir_torso[stall_start : stall_end + 1])), 3),
                    }
                )

        # Per-rep concentric high-frequency residual (tremor indicator vs static noise floor)
        c_slice = slice(conc_start, conc_end + 1)
        rep_hf_px = float(np.sqrt(np.var(res_x[c_slice]) + np.var(res_y[c_slice]))) if (conc_end - conc_start) >= 3 else 0.0
        tremor_ratio = (
            round(rep_hf_px / static_jitter_px, 2)
            if (static_jitter_px is not None and static_jitter_px > 1e-6)
            else None
        )

        # Symmetry at top frame if both left and right are visible
        if lv_all[t] >= 0.55 and rv_all[t] >= 0.55:
            sym_deltas.append(abs(float(lp_all[t, 1] - rp_all[t, 1])) / torso_px * 100.0)

        rep_records.append(
            {
                "rep": rep_i,
                "bottom_frame": int(frames[b]),
                "conc_start_frame": int(frames[conc_start]),
                "top_frame": int(frames[t]),
                "end_frame": int(frames[e]),
                "bottom_s": round(float(time_s[b]), 3),
                "conc_start_s": round(float(time_s[conc_start]), 3),
                "top_s": round(float(time_s[t]), 3),
                "end_s": round(float(time_s[e]), 3),
                "concentric_ms": max(1, conc_ms),
                "eccentric_ms": max(1, ecc_ms),
                "pause_bottom_ms": max(0, pause_bottom_ms),
                "rom": round(float(r["rom_up"]), 3),
                "rom_unit": sig_unit,
                "peak_velocity_torso_s": round(peak_v, 3),
                "mean_velocity_torso_s": round(mean_v, 3),
                "peak_velocity_px_s": round(peak_v * torso_px, 1),
                "mean_velocity_px_s": round(mean_v * torso_px, 1),
                "sticking_points": sticking_points,
                "concentric_hf_residual_px": round(rep_hf_px, 2),
                "tremor_to_noise_ratio": tremor_ratio,
                "mean_tracked_visibility": round(float(np.mean(tracked_vis[b : e + 1])), 3),
            }
        )

    # Set-level velocity loss & ROM drop
    vel_loss_first_last = None
    vel_loss_best_last = None
    peak_vel_loss_first_last = None
    rom_drop_pct = 0.0
    if len(rep_records) >= 2:
        v_first = rep_records[0]["mean_velocity_torso_s"]
        v_best = max(r["mean_velocity_torso_s"] for r in rep_records)
        v_last = rep_records[-1]["mean_velocity_torso_s"]
        if v_first > 1e-6:
            vel_loss_first_last = round((v_first - v_last) / v_first * 100.0, 1)
        if v_best > 1e-6:
            vel_loss_best_last = round((v_best - v_last) / v_best * 100.0, 1)

        pv_first = rep_records[0]["peak_velocity_torso_s"]
        pv_last = rep_records[-1]["peak_velocity_torso_s"]
        if pv_first > 1e-6:
            peak_vel_loss_first_last = round((pv_first - pv_last) / pv_first * 100.0, 1)

        rom_best = max(r["rom"] for r in rep_records)
        rom_last = rep_records[-1]["rom"]
        if rom_best > 1e-6:
            rom_drop_pct = round(max(0.0, (rom_best - rom_last) / rom_best * 100.0), 1)

    total_sticking = sum(len(r["sticking_points"]) for r in rep_records)
    sticking_reps = [r["rep"] for r in rep_records if r["sticking_points"]]

    # Per-region visibility diagnostics to help explain occlusion / framing failures
    vis_summary = {
        "mean_all": meta["mean_visibility_all"],
        "tracked_joint": round(float(np.mean(tracked_vis)), 4),
        "shoulders": round(float(0.5 * (df["left_shoulder_vis"].mean() + df["right_shoulder_vis"].mean())), 4),
        "elbows": round(float(0.5 * (df["left_elbow_vis"].mean() + df["right_elbow_vis"].mean())), 4),
        "wrists": round(float(0.5 * (df["left_wrist_vis"].mean() + df["right_wrist_vis"].mean())), 4),
        "hips": round(float(0.5 * (df["left_hip_vis"].mean() + df["right_hip_vis"].mean())), 4),
        "knees": round(float(0.5 * (df["left_knee_vis"].mean() + df["right_knee_vis"].mean())), 4),
        "ankles": round(float(0.5 * (df["left_ankle_vis"].mean() + df["right_ankle_vis"].mean())), 4),
        "low_vis_frame_ratio": round(float(np.mean(tracked_vis < 0.5)), 4),
    }

    telemetry = {
        "detected_reps": len(rep_records),
        "rep_concentric_ms": [r["concentric_ms"] for r in rep_records],
        "rep_eccentric_ms": [r["eccentric_ms"] for r in rep_records],
        "rep_pause_bottom_ms": [r["pause_bottom_ms"] for r in rep_records],
        "velocity_loss_first_to_last_pct": vel_loss_first_last,
        "velocity_loss_best_to_last_pct": vel_loss_best_last,
        "peak_velocity_loss_first_to_last_pct": peak_vel_loss_first_last,
        "velocity_loss_pct": int(round(max(0.0, min(100.0, vel_loss_best_last or 0.0)))),
        "rom_drop_pct": int(round(max(0.0, min(100.0, rom_drop_pct)))),
        "symmetry_delta_pct": round(float(np.mean(sym_deltas)), 1) if sym_deltas else None,
        "camera_angle": geom["camera_angle"],
        "backlight_warning": meta["backlight_warning"],
        "sticking_points_total": total_sticking,
        "sticking_reps": sticking_reps,
    }

    jitter = {
        "static_segment_source": static_source,
        "static_frame_count": int(np.sum(static_mask)),
        "static_jitter_std_px": round(static_jitter_px, 2) if static_jitter_px is not None else None,
        "static_jitter_std_norm": round(static_jitter_norm, 5) if static_jitter_norm is not None else None,
        "static_jitter_std_torso_pct": round(static_jitter_torso_pct, 2) if static_jitter_torso_pct is not None else None,
        "max_rep_tremor_to_noise_ratio": (
            max((r["tremor_to_noise_ratio"] for r in rep_records if r["tremor_to_noise_ratio"] is not None), default=None)
        ),
    }

    report: dict[str, Any] = {
        "video": meta,
        "geometry": geom,
        "config": {
            "exercise": exercise,
            "signal": sig_name,
            "signal_unit": sig_unit,
            "tracked_joint": tracked_joint,
            "side": side,
            "concentric_dir": conc_dir,
            "min_abs_rom": min_abs_rom,
            "auto_crop": auto_crop,
        },
        "visibility": vis_summary,
        "jitter": jitter,
        "telemetry": telemetry,
        "reps": rep_records,
        "artifacts": {
            "landmarks_csv": str(csv_path),
            "plot_png": str(out_dir / f"{stem}_pose.png"),
            "json": str(out_dir / f"{stem}_pose.json"),
        },
    }
    if crop_info is not None:
        report["auto_crop"] = crop_info

    json_path = out_dir / f"{stem}_pose.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Render diagnostic PNG plot
    plot_path = out_dir / f"{stem}_pose.png"
    render_plot(
        plot_path=plot_path,
        time_s=time_s,
        sig_conc=sig_conc,
        sig_unit=sig_unit,
        conc_vel=conc_vel_series,
        tracked_vis=tracked_vis,
        report=report,
    )

    return report


def render_plot(
    plot_path: Path,
    time_s: np.ndarray,
    sig_conc: np.ndarray,
    sig_unit: str,
    conc_vel: np.ndarray,
    tracked_vis: np.ndarray,
    report: dict[str, Any],
) -> None:
    fig, axes = plt.subplots(3, 1, figsize=(12, 9), dpi=140, constrained_layout=True)
    reps = report["reps"]
    cfg = report["config"]
    tel = report["telemetry"]
    jit = report["jitter"]

    # Panel 1: Position / Angle trace with rep phases and sticking points
    ax1 = axes[0]
    ax1.plot(time_s, sig_conc, color="#1f77b4", lw=1.6, label=f"{cfg['signal']} ({sig_unit}, oriented +conc)")
    for r in reps:
        ax1.axvspan(r["conc_start_s"], r["top_s"], color="#2ca02c", alpha=0.14)
        ax1.axvspan(r["top_s"], r["end_s"], color="#1f77b4", alpha=0.08)
        top_idx = int(np.argmin(np.abs(time_s - r["top_s"])))
        bot_idx = int(np.argmin(np.abs(time_s - r["bottom_s"])))
        ax1.scatter([r["bottom_s"]], [sig_conc[bot_idx]], color="#d62728", s=24, zorder=4)
        ax1.scatter([r["top_s"]], [sig_conc[top_idx]], color="#2ca02c", s=28, zorder=4)
        ax1.text(
            r["top_s"],
            sig_conc[top_idx],
            f" #{r['rep']}",
            fontsize=8,
            fontweight="bold",
            color="#111111",
            va="bottom",
        )
        for sp in r["sticking_points"]:
            ax1.axvspan(sp["start_s"], sp["end_s"], color="#ff7f0e", alpha=0.45)

    crop_tag = ""
    if report.get("auto_crop"):
        ac = report["auto_crop"]
        crop_tag = f" | crop={ac['start_s']:.1f}-{ac['end_s']:.1f}s ({ac['confidence']})"
    ax1.set_title(
        f"{report['video']['file']} | ex={cfg['exercise']} ({cfg['signal']}, side={cfg['side']}) | "
        f"reps={tel['detected_reps']} | v_loss(1->N)={tel['velocity_loss_first_to_last_pct']}% | "
        f"angle={tel['camera_angle']} | backlight={tel['backlight_warning']}{crop_tag}"
    )
    ax1.set_ylabel(f"Signal ({sig_unit})")
    ax1.grid(True, alpha=0.25)
    ax1.legend(loc="upper right", fontsize=8)

    # Panel 2: Concentric velocity + landmark visibility
    ax2 = axes[1]
    ax2.plot(time_s, conc_vel, color="#2ca02c", lw=1.4, label="Tracked point velocity (torso_len/s)")
    ax2.axhline(0.0, color="#666666", lw=0.8, ls="--")
    for r in reps:
        for sp in r["sticking_points"]:
            ax2.axvspan(sp["start_s"], sp["end_s"], color="#ff7f0e", alpha=0.45, label=None)
    ax2.set_ylabel("Velocity (torso_len/s)")
    ax2.set_xlabel("Time (s)")
    ax2.grid(True, alpha=0.25)
    ax2_r = ax2.twinx()
    ax2_r.plot(time_s, tracked_vis, color="#9467bd", lw=0.9, alpha=0.55, label="Tracked visibility")
    ax2_r.set_ylim(-0.05, 1.08)
    ax2_r.set_ylabel("Visibility", color="#9467bd")
    ax2.legend(loc="upper left", fontsize=8)

    # Panel 3: Per-rep velocity bars + HF residual vs static jitter noise floor
    ax3 = axes[2]
    if reps:
        xs = np.arange(1, len(reps) + 1)
        mean_vs = [r["mean_velocity_torso_s"] for r in reps]
        peak_vs = [r["peak_velocity_torso_s"] for r in reps]
        hf_px = [r["concentric_hf_residual_px"] for r in reps]
        w = 0.35
        ax3.bar(xs - w / 2, mean_vs, width=w, color="#2ca02c", alpha=0.85, label="Mean conc vel (torso/s)")
        ax3.bar(xs + w / 2, peak_vs, width=w, color="#1f77b4", alpha=0.75, label="Peak conc vel (torso/s)")
        ax3.set_xticks(xs)
        ax3.set_xticklabels([f"#{i}\n{r['concentric_ms']}ms" for i, r in zip(xs, reps)], fontsize=8)
        ax3.set_ylabel("Velocity (torso_len/s)")
        ax3.grid(True, axis="y", alpha=0.25)

        ax3_r = ax3.twinx()
        ax3_r.plot(xs, hf_px, color="#d62728", marker="o", lw=1.5, label="Conc HF residual (px)")
        if jit["static_jitter_std_px"] is not None:
            ax3_r.axhline(
                jit["static_jitter_std_px"],
                color="#d62728",
                ls=":",
                lw=1.3,
                label=f"Static jitter ({jit['static_jitter_std_px']} px)",
            )
        ax3_r.set_ylabel("HF residual / jitter (px)", color="#d62728")
        ax3.legend(loc="upper left", fontsize=8)
        ax3_r.legend(loc="upper right", fontsize=8)
    else:
        ax3.text(
            0.5,
            0.5,
            f"No reps detected (static jitter={jit['static_jitter_std_px']} px, "
            f"mean_vis={report['visibility']['mean_all']})",
            ha="center",
            va="center",
            transform=ax3.transAxes,
        )
        ax3.set_axis_off()

    fig.savefig(plot_path)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run MediaPipe Pose (full) analysis, rep counting, VBT, and jitter estimation."
    )
    parser.add_argument("video", type=Path, help="Input video file")
    parser.add_argument(
        "--exercise",
        type=str,
        default="auto",
        help=f"Exercise preset (default: auto). Supported: {', '.join(sorted(EXERCISES.keys()))}",
    )
    parser.add_argument("--start", type=float, default=None, help="Optional analysis start (s)")
    parser.add_argument("--end", type=float, default=None, help="Optional analysis end (s)")
    parser.add_argument(
        "--auto-crop",
        action="store_true",
        help="Automatically detect active working set [start_s, end_s] from landmark signals (default: off)",
    )
    parser.add_argument(
        "--signal",
        type=str,
        default=None,
        choices=[
            "elbow_angle",
            "knee_angle",
            "hip_angle",
            "ankle_angle",
            "knee_spread",
            "wrist_y",
            "hip_y",
            "shoulder_y",
            "ankle_y",
            "heel_y",
            "wrist_pca",
            "shoulder_pca",
        ],
        help="Override primary tracking signal",
    )
    parser.add_argument(
        "--concentric-dir",
        type=int,
        default=None,
        choices=[-1, 1],
        help="Override concentric direction (+1=signal rises, -1=signal falls)",
    )
    parser.add_argument(
        "--side",
        type=str,
        default="auto",
        choices=["auto", "left", "right", "both"],
        help="Body side to track (default: auto)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: research/video-bench/out/<stem>)",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL_PATH,
        help="Path to pose_landmarker_full.task",
    )
    args = parser.parse_args()

    if not args.video.exists():
        print(f"Error: video not found: {args.video}", file=sys.stderr)
        return 1

    model_path = ensure_model(args.model)
    out_dir = args.out_dir or (_BENCH_ROOT / "out" / args.video.stem)
    report = analyze_pose(
        video_path=args.video,
        exercise=args.exercise,
        out_dir=out_dir,
        model_path=model_path,
        start_s=args.start,
        end_s=args.end,
        signal_override=args.signal,
        concentric_dir_override=args.concentric_dir,
        side_arg=args.side,
        auto_crop=args.auto_crop,
    )
    summary = {
        "file": report["video"]["file"],
        "exercise": report["config"]["exercise"],
        "signal": report["config"]["signal"],
        "detected_reps": report["telemetry"]["detected_reps"],
        "velocity_loss_first_to_last_pct": report["telemetry"]["velocity_loss_first_to_last_pct"],
        "velocity_loss_best_to_last_pct": report["telemetry"]["velocity_loss_best_to_last_pct"],
        "sticking_reps": report["telemetry"]["sticking_reps"],
        "static_jitter_std_px": report["jitter"]["static_jitter_std_px"],
        "mean_visibility": report["visibility"]["mean_all"],
        "camera_angle": report["telemetry"]["camera_angle"],
        "backlight_warning": report["telemetry"]["backlight_warning"],
        "artifacts": report["artifacts"],
    }
    if report.get("auto_crop"):
        ac = report["auto_crop"]
        summary["auto_crop"] = {
            "start_s": ac["start_s"],
            "end_s": ac["end_s"],
            "confidence": ac["confidence"],
            "confidence_score": ac["confidence_score"],
        }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
