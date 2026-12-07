# Phase 1 — Offline Video Form-Check Research Bench

## 1. What Was Built

All bench files live inside `research/video-bench/` on branch `research/agy-video` (plus `video/` added to root `.gitignore` so Valentin's 5 source clips in `~/Code/coach/video/` can never be staged or committed).

- **Python environment**: `research/video-bench/.venv` created with `uv venv --python 3.12` (CPython 3.12.13). Installed `mediapipe==1.3.0`, `opencv-python==5.1.0.95`, `numpy==2.5.5`, `pandas==3.1.2`, `matplotlib==3.11.2`, `pillow==13.0.0`.
  - Note: `mediapipe==1.3.0` no longer ships legacy `mp.solutions`; `pose.py` uses `mediapipe.tasks.python.vision.PoseLandmarker` (`RunningMode.VIDEO`) with `pose_landmarker_full.task` (9.2 MB, stored in gitignored `models/`).
- **`scripts/prep.py`**: `ffprobe` metadata JSON (`_probe.json`), optional `--start`/`--end` trim, and 5x slowed 720p H.264 MP4 (`_x5.mp4`, `setpts=5*PTS`, short side `<=720`, `-an`, `crf 26`, CFR `src_fps/5` with zero frame duplication) so 1 fps VLM sampling yields effective 5 fps.
- **`scripts/pose.py`**: Native-FPS MediaPipe Pose Full on every frame; saves per-frame 33-landmark CSV (`_landmarks.csv`); aspect-ratio-corrected geometry (`camera_angle` including `front`/`back`/`diagonal_45`/`side_90`, torso-normalized signals); 85th-percentile background luma backlight detector; configurable per-exercise rep-counter state machine; per-rep concentric/eccentric/pause ms, peak & mean tracked-point velocity (`torso_len/s` and `px/s`), mid-concentric sticking points (`>150 ms` at `<=15%` reference peak velocity within 15–85% ROM), `velocity_loss_first_to_last_pct` & `velocity_loss_best_to_last_pct`; high-pass static landmark jitter vs concentric HF residual (tremor-to-noise ratio); outputs `_pose.json` + 3-panel `_pose.png`.
- **`scripts/collage.py`**: Scheme B storyboard JPEG (`_storyboard.jpg`, `~1024 px` wide, `quality=78`, auto-cropped around athlete bbox `+30%` padding) containing bottom + top tiles for rep 1, middle, penultimate, and last reps with timing/stall badges (and uniform 8-frame fallback if 0 reps detected).
- **`labels.csv`**: Unlabeled ground-truth template (`file,exercise,camera_angle,start_s,end_s,true_reps,stalls,tremor,near_failure,trainer_comments,trainer_points`) pre-listed with the 5 filenames.
- **`README.md`**: Setup, CLI usage, and `labels.csv` schema documentation.
- **Gitignore safeguards**: `research/video-bench/.gitignore` ignores `videos/*`, `out/*`, `.venv/`, `models/`, and media extensions (`*.mp4`, `*.mov`, etc.). Root `.gitignore` ignores `video/`. Originals in `~/Code/coach/video/` were left untouched and read via symlinks.

## 2. How to Run

```bash
PY=research/video-bench/.venv/bin/python
S=research/video-bench/scripts

# 1) Probe + 5x slowed clip (optional: --start S --end E)
"$PY" "$S/prep.py" "video/2026-12-07 16.28.14.mp4"

# 2) MediaPipe Pose Full + VBT + jitter + PNG plot
"$PY" "$S/pose.py" "video/2026-12-07 16.28.14.mp4" --exercise chest_press

# 3) Scheme B storyboard JPEG
"$PY" "$S/collage.py" "video/2026-12-07 16.28.14.mp4"
```

## 3. Blindness & Counter-Freeze Audit

Per advisor's contamination-control protocol (ground-truth message arrived at `2026-12-07T11:44:31Z`):

- **Run 1 (`--exercise auto`, untrimmed)** finished **before** `11:44 UTC` (`11:39–11:42 UTC`, original output mtimes `16:39–16:42 +05:00`), producing raw counts: `4, 6, 0, 5, 3`.
- **Run 2 (fixed per-exercise presets, untrimmed)**: `scripts/pose.py` was last modified at **`2026-12-07T11:44:25Z`** (6 seconds before the `11:44:31Z` ground-truth message) to add missing exercise presets (`hip_adduction`, `calf_raise`), rear-facing `back` camera detection, and `bg_p85` backlight detection, and the 5-video batch was launched before `11:44:31Z`. Its outputs completed at `11:46:03Z–11:46:20Z` (see mtimes below).
- **Changes to `pose.py` after `11:44 UTC`**: **none** (empty diff). Counter logic and all thresholds are frozen and committed as-is. Below are raw detected counts only (unscored).

## 4. Smoke-Test Results (All 5 Real Videos in `~/Code/coach/video/`, No Paid APIs)

All 5 clips ran cleanly through `prep.py` (5x duration, 5.46–15.71 MB, 0 dropped/duplicated frames), `pose.py`, and `collage.py` (152–207 KB JPEG storyboards, well under the 500 KB budget). All runs below are **untrimmed** (`0s` to end).

| File | Dur (s) | FPS | Res | Visual Exercise | Run 1 Raw Reps (`auto`, pre-11:44Z) | Run 2 Raw Reps (preset, frozen) | Run 2 Output mtime (UTC) | Sticking Points (Run 2) | Vel Loss % (1→N / best→N) | Static Jitter (px / % torso) | Mean Vis (all / tracked) | Notes on What Broke (angle, backlight, occlusion, dead time) |
|---|---:|---:|---|---|---:|---:|---|---|---|---:|---:|---|
| `2026-12-07 16.28.06.mp4` | 34.09 | 29.95 | 552×1280 | Hip adduction machine | 4 (`wrist_y`) | **13** (`hip_adduction` / `knee_spread`) | `11:46:03Z` | reps 4, 6, 8 (3 events) | `17.3%` / `71.4%` | `1.74 px` / `1.67%` | `0.80` / `0.97` | Right leg partially occluded by weight-stack tower; `auto` tracked stationary wrists (`wrist_y`) instead of knees; sit-down/adjustment at start adds extra cycle; `angle=front`. |
| `2026-12-07 16.28.11.mp4` | 41.20 | 30.00 | 552×1280 | Seated machine row | 6 (`wrist_y`) | **30** (`seated_row` / `elbow_angle`) | `11:46:09Z` | rep 6 (1 event) | `20.2%` / `66.2%` | `0.24 px` / `0.21%` | `0.72` / `0.72` | **Severe failure**: strict **rear view** (`angle=back`) + **harsh backlight** (`person_luma=41.2` vs `bg_p85=193.8`, `backlight=True`); wrists completely occluded behind torso (`wr_vis=0.095`), elbows noisy (`0.60`), causing massive over-counting from elbow-angle jitter + walk-in/walk-out. |
| `2026-12-07 16.28.14.mp4` | 37.17 | 30.00 | 552×1280 | Seated chest press | 0 (`shoulder_y`) | **13** (`chest_press` / `wrist_y`) | `11:46:06Z` | reps 4, 12 (2 events) | `20.6%` / `20.6%` | `0.89 px` / `0.94%` | `0.96` / `0.95` | Strict **front view** against bright window (`person_luma=83.2`, `bg_p85=184.6`, just below `backlight_warning` threshold of 105 delta); first ~18 s dead time (walk-in + hand/seat adjustments created false early cycles `#1–#5` before actual pressing started at ~18.5 s); `auto` was swamped by walk-in `shoulder_y` drop. |
| `2026-12-07 16.28.17.mp4` | 62.76 | 30.00 | 552×1280 | Seated DB bicep curl | 5 (`shoulder_y`) | **20** (`bicep_curl` / `wrist_y`) | `11:46:20Z` | reps 2, 5, 7, 8, 11 (7 events) | `-46.1%` / `0.0%` | `4.21 px` / `2.83%` | `0.80` / `0.45` | **Low floor front angle**: knees/thighs occlude wrists & elbows at bottom of every rep (`low_vis_ratio=59.2%`, `wr_vis=0.43`), spiking static wrist jitter to `4.21 px` (~5× clean baseline) and creating double-counted/noisy cycles + walk-in (`0–9 s`) & stand-up (`59–63 s`) artifacts. |
| `2026-12-07 16.28.20.mp4` | 38.90 | 29.95 | 552×1280 | Hack-squat calf raise | 3 (`knee_angle`) | **14** (`calf_raise` / `heel_y`) | `11:46:07Z` | rep 13 (2 events) | `-78.5%` / `0.0%` | `0.94 px` / `0.53%` | `0.74` / `0.86` | Clean `side_90` profile, good lighting; legs stay locked (~178°) so `auto` (`knee_angle`) only saw mount/dismount; `heel_y` waveform is razor-sharp during set (`9.5–35 s`), while untrimmed mount (`#1`, `2304 ms`) and dismount (`#13–#14`) added extra reps and corrupted `1→N` velocity loss (`-78.5%`). |

### Key Takeaways for Phase 2

1. **Untrimmed dead time (walk-in / setup / dismount) is the #1 error source** on otherwise clean signals (`16.28.06`, `16.28.14`, `16.28.20`): mount/dismount cycles inflate rep count and invert `first->last` velocity loss. Phase 2 should run with `labels.csv` `start_s`/`end_s` and evaluate automatic active-set cropping.
2. **Camera angle + occlusion are hard physical limits for MediaPipe**: rear-view row (`16.28.11`, `wr_vis=0.095`) and floor-level curl behind knees (`16.28.17`, `wr_vis=0.43`, `jitter=4.21 px`) confirm why `docs/video-form-check.md` needs the pre-set Camera Setup "traffic light" gate (`visibility > 0.65`, angle check, `bg_p85` backlight check).
3. **Tremor vs noise floor**: on unoccluded clips, MediaPipe Pose Full static jitter is remarkably tight (`0.24–1.74 px`, `<1.7%` torso length), while occluded wrists jump to `4.21 px` (`2.83%` torso). Distinguishing genuine muscle tremor from MediaPipe jitter requires `tracked_visibility >= 0.7` and comparing concentric HF residual against the clip's own static noise floor.

## 5. Blockers

- **None remaining.** Initial blocker (system Python 3.15 has no MediaPipe wheels; `mediapipe==1.3.0` dropped `mp.solutions`) was resolved via `uv venv --python 3.12` and `mediapipe.tasks.python.vision.PoseLandmarker` (`pose_landmarker_full.task`).
