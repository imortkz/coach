#!/usr/bin/env python3
"""Prepare a gym video for offline VLM and pose evaluation.

- Extracts video metadata via ffprobe.
- Optionally trims to [--start, --end] seconds.
- Produces <name>_x5.mp4 slowed 5x (setpts=5*PTS, 720p, -an, crf 26) so that
  1 fps VLM sampling (e.g. Gemini via OpenRouter) yields effective 5 fps.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any


def parse_rate(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "N/A"):
        return 0.0
    try:
        return float(Fraction(rate_str))
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe_video(video_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    raw = json.loads(res.stdout)

    vstream = next(
        (s for s in raw.get("streams", []) if s.get("codec_type") == "video"), None
    )
    if vstream is None:
        raise RuntimeError(f"No video stream found in {video_path}")

    width = int(vstream.get("width", 0))
    height = int(vstream.get("height", 0))

    rotation = 0
    for sd in vstream.get("side_data_list", []) or []:
        if "rotation" in sd:
            try:
                rotation = int(round(float(sd["rotation"])))
            except (TypeError, ValueError):
                pass
    tags = vstream.get("tags") or {}
    if rotation == 0 and "rotate" in tags:
        try:
            rotation = int(round(float(tags["rotate"])))
        except (TypeError, ValueError):
            pass

    if abs(rotation) % 180 == 90:
        display_width, display_height = height, width
    else:
        display_width, display_height = width, height

    avg_fps = parse_rate(vstream.get("avg_frame_rate"))
    r_fps = parse_rate(vstream.get("r_frame_rate"))
    fps = avg_fps if avg_fps > 0 else r_fps

    fmt = raw.get("format") or {}
    duration_s = float(vstream.get("duration") or fmt.get("duration") or 0.0)
    size_bytes = int(fmt.get("size") or video_path.stat().st_size)
    nb_frames_raw = vstream.get("nb_frames")
    nb_frames = (
        int(nb_frames_raw)
        if nb_frames_raw and str(nb_frames_raw).isdigit()
        else int(round(duration_s * fps))
    )

    return {
        "file": video_path.name,
        "path": str(video_path.resolve()),
        "codec": vstream.get("codec_name", "unknown"),
        "width": width,
        "height": height,
        "rotation": rotation,
        "display_width": display_width,
        "display_height": display_height,
        "fps": round(fps, 3),
        "r_frame_rate": round(r_fps, 3),
        "duration_s": round(duration_s, 3),
        "nb_frames": nb_frames,
        "size_bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "has_audio": any(
            s.get("codec_type") == "audio" for s in raw.get("streams", [])
        ),
    }


def compute_720p_scale(width: int, height: int, max_short: int = 720, max_long: int = 1280) -> tuple[int, int]:
    """Scale so short side <= max_short and long side <= max_long without upscaling."""
    short_side = min(width, height)
    long_side = max(width, height)
    scale = min(1.0, max_short / short_side, max_long / long_side)
    out_w = max(2, int(math.floor(width * scale / 2.0)) * 2)
    out_h = max(2, int(math.floor(height * scale / 2.0)) * 2)
    return out_w, out_h


def run_prep(
    video_path: Path,
    out_dir: Path,
    start_s: float | None = None,
    end_s: float | None = None,
    slowdown: float = 5.0,
    crf: int = 26,
    max_short: int = 720,
    save_trimmed: bool = False,
) -> dict[str, Any]:
    info = probe_video(video_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    stem = video_path.stem
    suffix = f"_x{int(slowdown)}" if float(slowdown).is_integer() else f"_x{slowdown:g}"
    slow_out = out_dir / f"{stem}{suffix}.mp4"

    trim_start = max(0.0, start_s) if start_s is not None else 0.0
    trim_end = min(info["duration_s"], end_s) if end_s is not None else info["duration_s"]
    if trim_end <= trim_start:
        raise ValueError(
            f"Invalid trim range: start={trim_start}s >= end={trim_end}s "
            f"(duration={info['duration_s']}s)"
        )

    out_w, out_h = compute_720p_scale(
        info["display_width"], info["display_height"], max_short=max_short
    )
    src_fps = info["fps"] if info["fps"] > 0 else 30.0
    out_fps = max(1.0, round(src_fps / slowdown, 3))

    vf_parts = [f"setpts={slowdown:g}*PTS"]
    if (out_w, out_h) != (info["display_width"], info["display_height"]):
        vf_parts.append(f"scale={out_w}:{out_h}")
    vf = ",".join(vf_parts)

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if start_s is not None:
        cmd += ["-ss", f"{trim_start:.3f}"]
    cmd += ["-i", str(video_path)]
    if end_s is not None:
        cmd += ["-t", f"{trim_end - trim_start:.3f}"]
    cmd += [
        "-vf",
        vf,
        "-an",
        "-fps_mode",
        "cfr",
        "-r",
        f"{out_fps:g}",
        "-c:v",
        "libx264",
        "-crf",
        str(crf),
        "-preset",
        "medium",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(slow_out),
    ]
    subprocess.run(cmd, check=True)

    slow_info = probe_video(slow_out)

    trimmed_out: Path | None = None
    if save_trimmed and (start_s is not None or end_s is not None):
        trimmed_out = out_dir / f"{stem}_trimmed.mp4"
        tcmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        if start_s is not None:
            tcmd += ["-ss", f"{trim_start:.3f}"]
        tcmd += ["-i", str(video_path)]
        if end_s is not None:
            tcmd += ["-t", f"{trim_end - trim_start:.3f}"]
        tcmd += [
            "-an",
            "-c:v",
            "libx264",
            "-crf",
            str(crf),
            "-preset",
            "fast",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(trimmed_out),
        ]
        subprocess.run(tcmd, check=True)

    result = {
        "source": info,
        "trim": {
            "start_s": round(trim_start, 3),
            "end_s": round(trim_end, 3),
            "trimmed_duration_s": round(trim_end - trim_start, 3),
        },
        "slowed": {
            "path": str(slow_out),
            "slowdown_factor": slowdown,
            "crf": crf,
            "width": slow_info["display_width"],
            "height": slow_info["display_height"],
            "fps": slow_info["fps"],
            "duration_s": slow_info["duration_s"],
            "nb_frames": slow_info["nb_frames"],
            "size_mb": slow_info["size_mb"],
            "effective_fps_at_1fps_sampling": round(slowdown, 2),
        },
        "trimmed_native_path": str(trimmed_out) if trimmed_out else None,
    }

    probe_json = out_dir / f"{stem}_probe.json"
    probe_json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Probe, optionally trim, and generate 5x slowed 720p video for VLM eval."
    )
    parser.add_argument("video", type=Path, help="Input video file")
    parser.add_argument("--start", type=float, default=None, help="Trim start (seconds)")
    parser.add_argument("--end", type=float, default=None, help="Trim end (seconds)")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: research/video-bench/out/<stem>)",
    )
    parser.add_argument(
        "--slowdown",
        type=float,
        default=5.0,
        help="Slowdown multiplier for setpts (default: 5.0)",
    )
    parser.add_argument("--crf", type=int, default=26, help="x264 CRF (default: 26)")
    parser.add_argument(
        "--max-short",
        type=int,
        default=720,
        help="Max short-side resolution (default: 720)",
    )
    parser.add_argument(
        "--save-trimmed",
        action="store_true",
        help="Also write native-speed trimmed MP4 when --start/--end are given",
    )
    args = parser.parse_args()

    if not args.video.exists():
        print(f"Error: video not found: {args.video}", file=sys.stderr)
        return 1

    bench_root = Path(__file__).resolve().parent.parent
    out_dir = args.out_dir or (bench_root / "out" / args.video.stem)

    result = run_prep(
        video_path=args.video,
        out_dir=out_dir,
        start_s=args.start,
        end_s=args.end,
        slowdown=args.slowdown,
        crf=args.crf,
        max_short=args.max_short,
        save_trimmed=args.save_trimmed,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
