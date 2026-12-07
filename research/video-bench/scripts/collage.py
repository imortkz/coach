#!/usr/bin/env python3
"""Generate Scheme B storyboard JPEG contact sheet per docs/video-form-check.md.

Selects key reps (rep 1, middle, penultimate, last), extracts bottom + top frames
at native resolution, auto-crops around the athlete (+30% padding for equipment),
stamps concise phase/timing labels, and writes a ~1024px JPEG (quality 78).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_BENCH_ROOT = Path(__file__).resolve().parent.parent


def select_key_reps(reps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    n = len(reps)
    if n == 0:
        return []
    if n <= 4:
        return list(reps)
    indices = [0, n // 2, n - 2, n - 1]
    seen: set[int] = set()
    chosen: list[dict[str, Any]] = []
    for idx in indices:
        if idx not in seen:
            seen.add(idx)
            chosen.append(reps[idx])
    return chosen


def compute_crop_box(
    bbox_norm: list[float] | None, width: int, height: int, pad_ratio: float = 0.30
) -> tuple[int, int, int, int]:
    if not bbox_norm or len(bbox_norm) != 4:
        return 0, 0, width, height
    x0, y0, x1, y1 = bbox_norm
    bw = max(0.15, x1 - x0)
    bh = max(0.15, y1 - y0)
    cx0 = max(0.0, x0 - bw * pad_ratio)
    cy0 = max(0.0, y0 - bh * pad_ratio)
    cx1 = min(1.0, x1 + bw * pad_ratio)
    cy1 = min(1.0, y1 + bh * pad_ratio)
    px0 = int(round(cx0 * width))
    py0 = int(round(cy0 * height))
    px1 = int(round(cx1 * width))
    py1 = int(round(cy1 * height))
    if (px1 - px0) < 64 or (py1 - py0) < 64:
        return 0, 0, width, height
    return px0, py0, px1, py1


def read_frames_by_index(video_path: Path, frame_indices: list[int]) -> dict[int, np.ndarray]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    out: dict[int, np.ndarray] = {}
    for fidx in sorted(set(frame_indices)):
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, fidx))
        ok, frame = cap.read()
        if ok and frame is not None:
            out[fidx] = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    cap.release()
    return out


def load_font(size: int) -> ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def build_storyboard(
    video_path: Path,
    pose_json_path: Path | None,
    out_path: Path,
    max_width: int = 1024,
    quality: int = 78,
    pad_ratio: float = 0.30,
) -> dict[str, Any]:
    pose_data: dict[str, Any] = {}
    if pose_json_path and pose_json_path.exists():
        pose_data = json.loads(pose_json_path.read_text(encoding="utf-8"))

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()

    reps = pose_data.get("reps") or []
    key_reps = select_key_reps(reps)
    bbox_norm = (pose_data.get("video") or {}).get("person_bbox_norm")
    crop_box = compute_crop_box(bbox_norm, width, height, pad_ratio=pad_ratio)

    tiles_spec: list[tuple[int, str]] = []
    mode = "reps"
    if key_reps:
        for r in key_reps:
            rep_num = r["rep"]
            conc_s = r["concentric_ms"] / 1000.0
            stall_tag = " STALL" if r.get("sticking_points") else ""
            tiles_spec.append((int(r["bottom_frame"]), f"#{rep_num} bottom"))
            tiles_spec.append((int(r["top_frame"]), f"#{rep_num} top ({conc_s:.2f}s){stall_tag}"))
    else:
        mode = "fallback_uniform"
        n_samples = 8
        idxs = np.linspace(0, max(0, total_frames - 1), n_samples).round().astype(int).tolist()
        for fidx in idxs:
            tiles_spec.append((fidx, f"t={fidx / max(fps, 1.0):.1f}s (no reps)"))

    frame_map = read_frames_by_index(video_path, [f for f, _ in tiles_spec])

    # Layout: 4 cols for >= 6 tiles (e.g. 4 reps -> 4x2), 2 cols for 1-2 reps
    n_tiles = len(tiles_spec)
    cols = 4 if n_tiles >= 6 else 2
    rows = math.ceil(n_tiles / cols)

    x0, y0, x1, y1 = crop_box
    crop_w = max(1, x1 - x0)
    crop_h = max(1, y1 - y0)

    gap = 4
    tile_w = (max_width - gap * (cols + 1)) // cols
    tile_h = max(64, int(round(tile_w * (crop_h / crop_w))))
    # Cap overly tall sheets to stay around ~1024x1024
    if rows * tile_h + gap * (rows + 1) > 1200:
        tile_h = (1200 - gap * (rows + 1)) // rows
        tile_w = max(64, int(round(tile_h * (crop_w / crop_h))))

    sheet_w = cols * tile_w + gap * (cols + 1)
    sheet_h = rows * tile_h + gap * (rows + 1)
    canvas = Image.new("RGB", (sheet_w, sheet_h), color=(18, 18, 22))
    draw = ImageDraw.Draw(canvas, "RGBA")
    font = load_font(max(12, tile_w // 18))

    for i, (fidx, label) in enumerate(tiles_spec):
        r_i = i // cols
        c_i = i % cols
        ox = gap + c_i * (tile_w + gap)
        oy = gap + r_i * (tile_h + gap)

        rgb = frame_map.get(fidx)
        if rgb is None:
            continue
        cropped = rgb[y0:y1, x0:x1]
        tile_img = Image.fromarray(cropped).resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        canvas.paste(tile_img, (ox, oy))

        # Label pill in top-left of tile
        bbox_txt = draw.textbbox((0, 0), label, font=font)
        tw = bbox_txt[2] - bbox_txt[0]
        th = bbox_txt[3] - bbox_txt[1]
        pad_x, pad_y = 6, 4
        bg_color = (180, 40, 20, 210) if "STALL" in label else (12, 12, 16, 200)
        draw.rectangle(
            [ox + 4, oy + 4, ox + 4 + tw + 2 * pad_x, oy + 4 + th + 2 * pad_y],
            fill=bg_color,
        )
        draw.text((ox + 4 + pad_x, oy + 4 + pad_y - 1), label, fill=(255, 255, 255, 255), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="JPEG", quality=quality, optimize=True)
    size_kb = round(out_path.stat().st_size / 1024.0, 1)

    return {
        "video": video_path.name,
        "mode": mode,
        "selected_reps": [r["rep"] for r in key_reps],
        "tiles": len(tiles_spec),
        "grid": f"{cols}x{rows}",
        "crop_box_px": list(crop_box),
        "output_path": str(out_path),
        "output_size_px": [sheet_w, sheet_h],
        "file_size_kb": size_kb,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build Scheme B storyboard JPEG from video + pose JSON."
    )
    parser.add_argument("video", type=Path, help="Input native-speed video file")
    parser.add_argument(
        "--pose-json",
        type=Path,
        default=None,
        help="Path to <stem>_pose.json (default: out/<stem>/<stem>_pose.json)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output JPEG path (default: out/<stem>/<stem>_storyboard.jpg)",
    )
    parser.add_argument("--max-width", type=int, default=1024, help="Max collage width (default: 1024)")
    parser.add_argument("--quality", type=int, default=78, help="JPEG quality (default: 78)")
    parser.add_argument("--pad", type=float, default=0.30, help="Auto-crop padding ratio (default: 0.30)")
    args = parser.parse_args()

    if not args.video.exists():
        print(f"Error: video not found: {args.video}", file=sys.stderr)
        return 1

    stem = args.video.stem
    default_dir = _BENCH_ROOT / "out" / stem
    pose_json = args.pose_json or (default_dir / f"{stem}_pose.json")
    out_path = args.out or (default_dir / f"{stem}_storyboard.jpg")

    res = build_storyboard(
        video_path=args.video,
        pose_json_path=pose_json if pose_json.exists() else None,
        out_path=out_path,
        max_width=args.max_width,
        quality=args.quality,
        pad_ratio=args.pad,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
