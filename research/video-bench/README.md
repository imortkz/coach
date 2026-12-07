# GymCoach Video Form-Check — Offline Research Bench

Offline evaluation harness for testing `docs/video-form-check.md` (MediaPipe Pose telemetry, Scheme B storyboards, and 5x slowed video for 1 fps VLM sampling) on real gym footage before writing any production UI/backend code.

## Directory Layout

- `videos/` — gitignored local video drop or symlinks to `~/Code/coach/video/` (never commit media files).
- `out/` — gitignored per-video outputs (`_probe.json`, `_x5.mp4`, `_landmarks.csv`, `_pose.json`, `_pose.png`, `_storyboard.jpg`).
- `models/` — gitignored MediaPipe Pose Full `.task` model (downloaded on first run by `pose.py`).
- `.venv/` — gitignored Python 3.12 virtualenv (`uv venv --python 3.12`).
- `scripts/` — `prep.py`, `pose.py`, `collage.py`.
- `labels.csv` — ground-truth annotation template for Phase 2 evaluation.
- `PHASE1.md` — Phase 1 build summary and smoke-test report on real gym clips.

## Environment Setup

System Python 3.15 has no MediaPipe wheels; use Python 3.12 via `uv`:

```bash
cd research/video-bench
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

## Usage

### 1. Probe, trim, and generate 5x slowed 720p clip (`prep.py`)

Slows video 5x (`setpts=5*PTS`, 720p, `-an`, `crf 26`) so Gemini via OpenRouter (which samples at 1 fps and ignores FPS parameters) sees an effective 5 fps.

```bash
.venv/bin/python scripts/prep.py "../../video/2026-12-07 16.28.06.mp4"
# With optional trim (seconds):
.venv/bin/python scripts/prep.py "../../video/2026-12-07 16.28.06.mp4" --start 5.0 --end 28.0
```

### 2. Native-FPS MediaPipe Pose Full + VBT + Jitter (`pose.py`)

Runs MediaPipe PoseLandmarker (full model) on every frame at native FPS, writes per-frame landmarks CSV, counts reps via a configurable joint-angle / vertical-position state machine, detects mid-concentric sticking points (`>150 ms`), computes velocity loss (`first->last` and `best->last`), estimates static landmark jitter vs concentric HF residual, and plots position/velocity per rep.

```bash
.venv/bin/python scripts/pose.py "../../video/2026-12-07 16.28.06.mp4" --exercise auto
# Or with an explicit exercise preset / trim window:
.venv/bin/python scripts/pose.py "../../video/2026-12-07 16.28.06.mp4" --exercise chest_press --start 5.0 --end 28.0
```

Supported `--exercise` presets: `auto`, `chest_press`, `machine_chest_press`, `bench_press`, `incline_press`, `shoulder_press`, `overhead_press`, `lat_pulldown`, `pull_up`, `cable_row`, `seated_row`, `barbell_row`, `squat`, `leg_press`, `deadlift`, `rdl`, `leg_extension`, `leg_curl`, `curl`, `bicep_curl`, `cable_curl`, `lateral_raise`, `tricep_pushdown`, `dips`.

### 3. Scheme B Storyboard Collage (`collage.py`)

Builds a `~1024px` JPEG contact sheet (`quality=78`) containing bottom + top frames for rep 1, middle rep, penultimate rep, and last rep, auto-cropped around the athlete (`+30%` padding) with timing labels.

```bash
.venv/bin/python scripts/collage.py "../../video/2026-12-07 16.28.06.mp4"
```

## `labels.csv` Format

| Column | Format / Example |
|---|---|
| `file` | Exact filename in `video/` (e.g. `2026-12-07 16.28.06.mp4`) |
| `exercise` | Exercise preset name (e.g. `chest_press`, `squat`, `lat_pulldown`) |
| `camera_angle` | `front`, `diagonal_45`, `side_90` |
| `start_s`, `end_s` | Working set trim window in seconds (excludes walk-in/walk-out) |
| `true_reps` | Integer count of completed reps |
| `stalls` | Semicolon- or comma-separated rep numbers with visible sticking points (e.g. `6;7`) |
| `tremor` | `n` or `y (rep 7)` / `y;6;7` |
| `near_failure` | `y` or `n` |
| `trainer_comments` | Free-text coach assessment |
| `trainer_points` | Semicolon-separated atomic remarks (e.g. `good lockout;hips lift on rep 7;elbow flare late`) |
