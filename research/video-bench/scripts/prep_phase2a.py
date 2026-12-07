#!/usr/bin/env python3
"""Build isolated Phase 2a form-evaluation input bundles (Schemes A, B, C, D).

Generates scheme-specific bundles under research/video-bench/phase2a/inputs/:
  A/: settled-window clip slowed 5x (720p, no audio) + note.txt + <stem>_context.txt
  B/: Scheme B storyboard JPEG + auto-crop telemetry JSON + <stem>_context.txt
  C/: same telemetry JSON + 5x slowed clip of last 3 detected reps (+/-1s margin)
      + note.txt + <stem>_context.txt
  D/: settled-window clip with MediaPipe Pose skeleton overlay, slowed 5x (720p,
      no audio) + note.txt + <stem>_context.txt

No model/API calls; no changes to the frozen rep counter.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

_SCRIPTS_DIR = Path(__file__).resolve().parent
_BENCH_ROOT = _SCRIPTS_DIR.parent
_REPO_ROOT = _BENCH_ROOT.parent.parent

if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from collage import build_storyboard
from pose import DEFAULT_MODEL_PATH, ensure_model
from prep import compute_720p_scale, probe_video

# Standard MediaPipe Pose 33-landmark skeleton connections (body + limbs + feet/hands)
POSE_CONNECTIONS: list[tuple[int, int]] = [
    # Torso
    (11, 12), (11, 23), (12, 24), (23, 24),
    # Left arm
    (11, 13), (13, 15), (15, 17), (15, 19), (15, 21), (17, 19),
    # Right arm
    (12, 14), (14, 16), (16, 18), (16, 20), (16, 22), (18, 20),
    # Left leg & foot
    (23, 25), (25, 27), (27, 29), (27, 31), (29, 31),
    # Right leg & foot
    (24, 26), (26, 28), (28, 30), (28, 32), (30, 32),
    # Head / face anchor (minimal nose-to-ears/eyes)
    (0, 2), (0, 5), (2, 7), (5, 8),
]

TARGET_VIDEOS: list[dict[str, str]] = [
    {
        "stem": "2026-12-07 16.28.06",
        "exercise_label": "Hip adduction (seated machine)",
    },
    {
        "stem": "2026-12-07 16.28.14",
        "exercise_label": "Seated chest press (machine)",
    },
    {
        "stem": "2026-12-07 16.28.20",
        "exercise_label": "Calf raise (hack squat machine)",
    },
]

NOTE_5X_TEXT = "video slowed 5x, divide all times by 5\n"


def choose_settled_window(pose_data: dict[str, Any]) -> tuple[float, float, list[list[float]]]:
    """Select the settled segment from active_set diagnostics containing the working set."""
    ac = pose_data.get("auto_crop") or {}
    segs: list[list[float]] = (ac.get("diagnostics") or {}).get("settled_segments_s") or []
    crop_start = float(ac.get("start_s", 0.0))
    crop_end = float(ac.get("end_s", pose_data["video"]["duration_s"]))
    crop_mid = 0.5 * (crop_start + crop_end)

    if not segs:
        return crop_start, crop_end, []

    # Pick the settled segment covering the active working set (or highest overlap)
    best_seg = None
    best_overlap = -1.0
    for s0, s1 in segs:
        if s0 <= crop_mid <= s1:
            best_seg = (float(s0), float(s1))
            break
        ov = max(0.0, min(float(s1), crop_end) - max(float(s0), crop_start))
        if ov > best_overlap:
            best_overlap = ov
            best_seg = (float(s0), float(s1))

    assert best_seg is not None
    return best_seg[0], best_seg[1], segs


def choose_last3_window(
    pose_data: dict[str, Any], margin_s: float = 1.0
) -> tuple[float, float, list[int]]:
    """Return [start_s, end_s] around the last 3 detected reps with +/- margin_s."""
    reps = pose_data.get("reps") or []
    dur = float(pose_data["video"]["duration_s"])
    if not reps:
        return 0.0, dur, []
    last3 = reps[-3:]
    start_s = max(0.0, float(last3[0]["bottom_s"]) - margin_s)
    end_s = min(dur, float(last3[-1]["end_s"]) + margin_s)
    return round(start_s, 3), round(end_s, 3), [int(r["rep"]) for r in last3]


def encode_slowed_clip(
    video_path: Path,
    out_path: Path,
    start_s: float,
    end_s: float,
    slowdown: float = 5.0,
    crf: int = 26,
    max_short: int = 720,
) -> dict[str, Any]:
    """Trim [start_s, end_s] and encode 5x slowed 720p H.264 MP4 with no audio."""
    info = probe_video(video_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_w, out_h = compute_720p_scale(
        info["display_width"], info["display_height"], max_short=max_short
    )
    src_fps = info["fps"] if info["fps"] > 0 else 30.0
    out_fps = max(1.0, round(src_fps / slowdown, 3))

    vf_parts = [f"setpts={slowdown:g}*(PTS-STARTPTS)"]
    if (out_w, out_h) != (info["display_width"], info["display_height"]):
        vf_parts.append(f"scale={out_w}:{out_h}")
    vf = ",".join(vf_parts)

    native_dur = end_s - start_s
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start_s:.3f}",
        "-t", f"{native_dur:.3f}",
        "-i", str(video_path),
        "-vf", vf,
        "-an",
        "-fps_mode", "cfr",
        "-r", f"{out_fps:g}",
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", "medium",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    out_info = probe_video(out_path)
    expected_dur = native_dur * slowdown
    if abs(out_info["duration_s"] - expected_dur) > max(2.5, 0.08 * expected_dur):
        raise RuntimeError(
            f"Slowdown duration mismatch for {out_path.name}: "
            f"got {out_info['duration_s']}s, expected ~{expected_dur:.2f}s"
        )
    return {
        "path": str(out_path),
        "start_s": round(start_s, 3),
        "end_s": round(end_s, 3),
        "native_duration_s": round(end_s - start_s, 3),
        "encoded_duration_s": out_info["duration_s"],
        "width": out_info["display_width"],
        "height": out_info["display_height"],
        "fps": out_info["fps"],
        "nb_frames": out_info["nb_frames"],
        "size_bytes": out_path.stat().st_size,
        "size_mb": round(out_path.stat().st_size / (1024 * 1024), 2),
    }


def build_clean_telemetry(pose_data: dict[str, Any]) -> dict[str, Any]:
    """Extract clean auto-crop telemetry JSON for Scheme B and C evaluators."""
    v = pose_data["video"]
    cfg = pose_data["config"]
    tel = pose_data["telemetry"]
    vis = pose_data["visibility"]
    jit = pose_data["jitter"]

    clean_reps: list[dict[str, Any]] = []
    for r in pose_data.get("reps") or []:
        clean_reps.append(
            {
                "rep": r["rep"],
                "bottom_s": r["bottom_s"],
                "conc_start_s": r["conc_start_s"],
                "top_s": r["top_s"],
                "end_s": r["end_s"],
                "concentric_ms": r["concentric_ms"],
                "eccentric_ms": r["eccentric_ms"],
                "pause_bottom_ms": r["pause_bottom_ms"],
                "rom": r["rom"],
                "rom_unit": r["rom_unit"],
                "peak_velocity_torso_s": r["peak_velocity_torso_s"],
                "mean_velocity_torso_s": r["mean_velocity_torso_s"],
                "peak_velocity_px_s": r["peak_velocity_px_s"],
                "mean_velocity_px_s": r["mean_velocity_px_s"],
                "sticking_points": r["sticking_points"],
                "concentric_hf_residual_px": r["concentric_hf_residual_px"],
                "tremor_to_noise_ratio": r["tremor_to_noise_ratio"],
                "mean_tracked_visibility": r["mean_tracked_visibility"],
            }
        )

    return {
        "video": {
            "file": v["file"],
            "duration_s": v["duration_s"],
            "fps": v["fps"],
            "analyzed_start_s": v["analyzed_start_s"],
            "analyzed_end_s": v["analyzed_end_s"],
        },
        "config": {
            "exercise": cfg["exercise"],
            "signal": cfg["signal"],
            "signal_unit": cfg["signal_unit"],
            "tracked_joint": cfg["tracked_joint"],
            "side": cfg["side"],
        },
        "telemetry": {
            "detected_reps": tel["detected_reps"],
            "rep_concentric_ms": tel["rep_concentric_ms"],
            "rep_eccentric_ms": tel["rep_eccentric_ms"],
            "rep_pause_bottom_ms": tel["rep_pause_bottom_ms"],
            "velocity_loss_first_to_last_pct": tel["velocity_loss_first_to_last_pct"],
            "velocity_loss_best_to_last_pct": tel["velocity_loss_best_to_last_pct"],
            "peak_velocity_loss_first_to_last_pct": tel["peak_velocity_loss_first_to_last_pct"],
            "velocity_loss_pct": tel["velocity_loss_pct"],
            "rom_drop_pct": tel["rom_drop_pct"],
            "symmetry_delta_pct": tel["symmetry_delta_pct"],
            "camera_angle": tel["camera_angle"],
            "backlight_warning": tel["backlight_warning"],
            "sticking_points_total": tel["sticking_points_total"],
            "sticking_reps": tel["sticking_reps"],
        },
        "visibility": vis,
        "jitter": {
            "static_jitter_std_px": jit["static_jitter_std_px"],
            "static_jitter_std_torso_pct": jit["static_jitter_std_torso_pct"],
            "max_rep_tremor_to_noise_ratio": jit["max_rep_tremor_to_noise_ratio"],
        },
        "reps": clean_reps,
    }


def draw_skeleton_on_frame(frame_bgr: np.ndarray, lms: list[Any]) -> np.ndarray:
    """Draw MediaPipe Pose skeleton onto a BGR frame (color-coded by visibility)."""
    h, w = frame_bgr.shape[:2]
    out = frame_bgr.copy()
    thick = max(2, int(round(min(w, h) / 220)))
    radius = max(3, int(round(min(w, h) / 150)))

    pts: list[tuple[int, int, float]] = []
    for lm in lms:
        px = int(round(float(lm.x) * w))
        py = int(round(float(lm.y) * h))
        vis = float(lm.visibility if lm.visibility is not None else 0.0)
        pts.append((px, py, vis))

    # Draw bones first
    for i, j in POSE_CONNECTIONS:
        x0, y0, v0 = pts[i]
        x1, y1, v1 = pts[j]
        min_v = min(v0, v1)
        if min_v < 0.30:
            continue
        color = (0, 230, 120) if min_v >= 0.55 else (0, 170, 255)
        cv2.line(out, (x0, y0), (x1, y1), color, thickness=thick, lineType=cv2.LINE_AA)

    # Draw joints on top
    for idx, (px, py, vis) in enumerate(pts):
        if idx in (1, 3, 4, 6, 9, 10):  # skip minor inner facial points
            continue
        if vis < 0.30:
            continue
        color = (255, 255, 0) if vis >= 0.55 else (0, 140, 255)
        cv2.circle(out, (px, py), radius, color, -1, lineType=cv2.LINE_AA)
        cv2.circle(out, (px, py), radius, (20, 20, 20), 1, lineType=cv2.LINE_AA)

    return out


def encode_skeleton_slowed_clip(
    video_path: Path,
    model_path: Path,
    out_path: Path,
    start_s: float,
    end_s: float,
    slowdown: float = 5.0,
    crf: int = 26,
    max_short: int = 720,
) -> dict[str, Any]:
    """Run MediaPipe Pose on [start_s, end_s], draw skeleton, encode 5x slowed 720p MP4."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 0 or not math.isfinite(fps):
        fps = 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    start_frame = max(0, int(round(start_s * fps)))
    end_frame = min(total_frames - 1, int(round(end_s * fps)))
    out_w, out_h = compute_720p_scale(width, height, max_short=max_short)
    out_fps = max(1.0, round(fps / slowdown, 3))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{out_w}x{out_h}",
        "-r", f"{out_fps:g}",
        "-i", "-",
        "-an",
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", "medium",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.45,
        min_pose_presence_confidence=0.45,
        min_tracking_confidence=0.45,
    )

    frame_idx = 0
    written = 0
    detected = 0
    last_ts_ms = -1

    try:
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

                ts_ms = int(round((frame_idx / fps) * 1000.0))
                if ts_ms <= last_ts_ms:
                    ts_ms = last_ts_ms + 1
                last_ts_ms = ts_ms

                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
                res = landmarker.detect_for_video(mp_img, ts_ms)

                if res.pose_landmarks and len(res.pose_landmarks) > 0:
                    detected += 1
                    drawn = draw_skeleton_on_frame(frame_bgr, res.pose_landmarks[0])
                else:
                    drawn = frame_bgr

                if (out_w, out_h) != (width, height):
                    drawn = cv2.resize(drawn, (out_w, out_h), interpolation=cv2.INTER_AREA)

                proc.stdin.write(drawn.tobytes())
                written += 1
                frame_idx += 1
    finally:
        cap.release()
        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg failed with exit code {ret} for {out_path}")

    out_info = probe_video(out_path)
    return {
        "path": str(out_path),
        "start_s": round(start_s, 3),
        "end_s": round(end_s, 3),
        "native_duration_s": round(end_s - start_s, 3),
        "encoded_duration_s": out_info["duration_s"],
        "width": out_info["display_width"],
        "height": out_info["display_height"],
        "fps": out_info["fps"],
        "nb_frames": out_info["nb_frames"],
        "pose_detected_ratio": round(detected / max(written, 1), 4),
        "size_bytes": out_path.stat().st_size,
        "size_mb": round(out_path.stat().st_size / (1024 * 1024), 2),
    }


def write_context_txt(path: Path, stem: str, exercise_label: str, camera_angle: str) -> None:
    content = (
        f"Video: {stem}\n"
        f"Exercise: {exercise_label}\n"
        f"Camera angle: {camera_angle}\n"
        f"Context: Working set performed on a gym machine.\n"
    )
    path.write_text(content, encoding="utf-8")


def build_all_bundles(
    inputs_root: Path, model_path: Path, skip_existing_d: bool = False
) -> dict[str, Any]:
    dirs = {k: inputs_root / k for k in ("A", "B", "C", "D")}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)

    # Write 5x speed note in all bundles containing 5x-slowed videos
    for scheme in ("A", "C", "D"):
        (dirs[scheme] / "note.txt").write_text(NOTE_5X_TEXT, encoding="utf-8")

    summary: dict[str, Any] = {"inputs_root": str(inputs_root), "videos": []}

    for item in TARGET_VIDEOS:
        stem = item["stem"]
        exercise_label = item["exercise_label"]
        video_path = _REPO_ROOT / "video" / f"{stem}.mp4"
        pose_json_path = _BENCH_ROOT / "out" / stem / f"{stem}_pose.json"

        if not video_path.exists():
            raise FileNotFoundError(f"Source video missing: {video_path}")
        if not pose_json_path.exists():
            raise FileNotFoundError(f"Auto-crop pose JSON missing: {pose_json_path}")

        pose_data = json.loads(pose_json_path.read_text(encoding="utf-8"))
        camera_angle = str(pose_data["telemetry"]["camera_angle"])

        settled_start, settled_end, all_settled_segs = choose_settled_window(pose_data)
        last3_start, last3_end, last3_reps = choose_last3_window(pose_data, margin_s=1.0)

        # Write context.txt into every bundle
        for scheme in ("A", "B", "C", "D"):
            write_context_txt(
                dirs[scheme] / f"{stem}_context.txt",
                stem=stem,
                exercise_label=exercise_label,
                camera_angle=camera_angle,
            )

        # Scheme A: settled-window clip slowed 5x (720p, no audio)
        a_mp4 = dirs["A"] / f"{stem}_x5.mp4"
        a_info = encode_slowed_clip(video_path, a_mp4, settled_start, settled_end, slowdown=5.0)

        # Scheme B: storyboard JPEG per agy spec + clean telemetry JSON
        b_jpg = dirs["B"] / f"{stem}_storyboard.jpg"
        existing_jpg = _BENCH_ROOT / "out" / stem / f"{stem}_storyboard.jpg"
        if existing_jpg.exists():
            shutil.copy2(existing_jpg, b_jpg)
            b_story = {
                "path": str(b_jpg),
                "size_bytes": b_jpg.stat().st_size,
                "size_kb": round(b_jpg.stat().st_size / 1024.0, 1),
            }
        else:
            res_sb = build_storyboard(video_path, pose_json_path, b_jpg)
            b_story = {
                "path": str(b_jpg),
                "size_bytes": b_jpg.stat().st_size,
                "size_kb": res_sb["file_size_kb"],
            }

        clean_tel = build_clean_telemetry(pose_data)
        b_tel_path = dirs["B"] / f"{stem}_telemetry.json"
        b_tel_path.write_text(json.dumps(clean_tel, indent=2) + "\n", encoding="utf-8")

        # Scheme C: same telemetry JSON + 5x slowed clip of last 3 detected reps (+/-1s)
        c_tel_path = dirs["C"] / f"{stem}_telemetry.json"
        c_tel_path.write_text(json.dumps(clean_tel, indent=2) + "\n", encoding="utf-8")
        c_mp4 = dirs["C"] / f"{stem}_last3_x5.mp4"
        c_info = encode_slowed_clip(video_path, c_mp4, last3_start, last3_end, slowdown=5.0)

        # Scheme D: settled-window clip with MediaPipe skeleton overlay, slowed 5x
        d_mp4 = dirs["D"] / f"{stem}_skeleton_x5.mp4"
        if skip_existing_d and d_mp4.exists() and d_mp4.stat().st_size > 100_000:
            d_probe = probe_video(d_mp4)
            d_info = {
                "path": str(d_mp4),
                "start_s": round(settled_start, 3),
                "end_s": round(settled_end, 3),
                "native_duration_s": round(settled_end - settled_start, 3),
                "encoded_duration_s": d_probe["duration_s"],
                "width": d_probe["display_width"],
                "height": d_probe["display_height"],
                "fps": d_probe["fps"],
                "nb_frames": d_probe["nb_frames"],
                "size_bytes": d_mp4.stat().st_size,
                "size_mb": round(d_mp4.stat().st_size / (1024 * 1024), 2),
            }
        else:
            d_info = encode_skeleton_slowed_clip(
                video_path, model_path, d_mp4, settled_start, settled_end, slowdown=5.0
            )

        summary["videos"].append(
            {
                "stem": stem,
                "exercise": pose_data["config"]["exercise"],
                "exercise_label": exercise_label,
                "camera_angle": camera_angle,
                "full_duration_s": pose_data["video"]["duration_s"],
                "auto_crop_window_s": [
                    pose_data["auto_crop"]["start_s"],
                    pose_data["auto_crop"]["end_s"],
                ],
                "all_settled_segments_s": all_settled_segs,
                "settled_window_s": [settled_start, settled_end],
                "last3_reps": last3_reps,
                "last3_window_s": [last3_start, last3_end],
                "A": a_info,
                "B": {
                    "storyboard": b_story,
                    "telemetry_bytes": b_tel_path.stat().st_size,
                },
                "C": {
                    "telemetry_bytes": c_tel_path.stat().st_size,
                    "clip": c_info,
                },
                "D": d_info,
            }
        )

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Phase 2a scheme input bundles (A, B, C, D).")
    parser.add_argument(
        "--out-root",
        type=Path,
        default=_BENCH_ROOT / "phase2a" / "inputs",
        help="Root directory for scheme folders A/, B/, C/, D/",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL_PATH,
        help="Path to pose_landmarker_full.task",
    )
    parser.add_argument(
        "--skip-existing-d",
        action="store_true",
        help="Reuse existing Scheme D skeleton videos if already generated",
    )
    args = parser.parse_args()
    model_path = ensure_model(args.model)
    summary = build_all_bundles(args.out_root, model_path, skip_existing_d=args.skip_existing_d)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
