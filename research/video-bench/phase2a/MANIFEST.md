# Phase 2a — Form-Evaluation Input Bundles Manifest

Prep artifacts for isolated single-scheme form-evaluation experiments on the **3 high-confidence clips** from Phase 1b (`16.28.06`, `16.28.14`, `16.28.20`). No model/API calls were made and the rep counter in `scripts/pose.py` remains frozen.

- **Generator script**: [`scripts/prep_phase2a.py`](../scripts/prep_phase2a.py)
- **Bundle root (gitignored)**: `research/video-bench/phase2a/inputs/` (`A/`, `B/`, `C/`, `D/`)
- **Reproduce command**:
  ```bash
  research/video-bench/.venv/bin/python research/video-bench/scripts/prep_phase2a.py
  ```

---

## 1. Selected Windows per Video

For Schemes **A** and **D**, windows use the **wider settled-posture segment** from `active_set` diagnostics (`settled_segments_s` covering the working set) rather than the tighter rep crop so no genuine reps are clipped out of the video shown to evaluators. For Scheme **C**, windows cover the **last 3 auto-crop detected reps** with `±1.0 s` margin clamped to `[0, duration_s]`.

| Video Stem | Exercise (in `context.txt`) | Camera Angle | Full Dur (s) | Auto-Crop Rep Window (s) | All `settled_segments_s` | **Chosen Settled Window (A, D)** | Last 3 Detected Reps | **Last-3 Window ±1 s (C)** |
|---|---|---|---:|---|---|---|---|---|
| `2026-12-07 16.28.06` | Hip adduction (seated machine) | `front` | 34.094 | `6.612 – 33.994` (`11` reps) | `[[3.24, 33.99]]` | **`3.240 – 33.990`** (`30.75 s` native) | `#9, #10, #11` (`29.720 – 33.894 s`) | **`28.720 – 34.094`** (`5.374 s` native) |
| `2026-12-07 16.28.14` | Seated chest press (machine) | `front` | 37.165 | `18.399 – 36.999` (`8` reps) | `[[6.37, 8.90], [9.63, 37.00]]` | **`9.630 – 37.000`** (`27.37 s` native) | `#6, #7, #8` (`28.666 – 36.999 s`) | **`27.666 – 37.165`** (`9.499 s` native) |
| `2026-12-07 16.28.20` | Calf raise (hack squat machine) | `side_90` | 38.897 | `9.282 – 35.959` (`12` reps) | `[[3.37, 35.96]]` | **`3.370 – 35.960`** (`32.59 s` native) | `#10, #11, #12` (`28.948 – 35.959 s`) | **`27.948 – 36.959`** (`9.011 s` native) |

*Note on `16.28.14`*: `active_set` reported a short early settled segment `[6.37, 8.90]` separated by a `0.73 s` seated adjustment from the main settled segment `[9.63, 37.00]` that contains the working set (`18.40–37.00 s`). Using `[9.63, 37.00]` preserves `8.77 s` of seated pre-set margin before rep 1.

---

## 2. Bundle Inventory & Sizes

All media under `phase2a/inputs/` is gitignored via `research/video-bench/.gitignore`. Every bundle includes `<stem>_context.txt` (exercise name, camera angle, machine working-set context; no exercise names in filenames). Bundles with 5× slowed MP4 clips (`A/`, `C/`, `D/`) include `note.txt` (`video slowed 5x, divide all times by 5`).

### Scheme A — `phase2a/inputs/A/` (5× slowed settled-window clip, 720p, no audio)

| File | Native Window (s) | Encoded Dur (s) | Res | FPS | Frames | Size |
|---|---:|---:|---|---:|---:|---:|
| `2026-12-07 16.28.06_x5.mp4` | `3.240 – 33.990` (`30.75 s`) | `153.782` | `552×1280` | `5.989` | `921` | `4.88 MB` (`5,114,264 B`) |
| `2026-12-07 16.28.14_x5.mp4` | `9.630 – 37.000` (`27.37 s`) | `137.000` | `552×1280` | `6.000` | `822` | `5.27 MB` (`5,522,493 B`) |
| `2026-12-07 16.28.20_x5.mp4` | `3.370 – 35.960` (`32.59 s`) | `163.105` | `552×1280` | `5.990` | `977` | `4.75 MB` (`4,977,332 B`) |
| `note.txt` | — | — | — | — | — | `39 B` |
| `2026-12-07 16.28.{06,14,20}_context.txt` | — | — | — | — | — | `137 B / 135 B / 140 B` |

### Scheme B — `phase2a/inputs/B/` (Storyboard JPEG + auto-crop telemetry JSON)

| File | Description | Size |
|---|---|---:|
| `2026-12-07 16.28.06_storyboard.jpg` | 4×2 contact sheet (`reps [1, 6, 10, 11]` bottom+top, `1024×1044`) | `161.3 KB` (`165,168 B`) |
| `2026-12-07 16.28.06_telemetry.json` | Auto-crop reps, VBT, sticking points, vel loss, angle, backlight, visibility | `7.7 KB` (`7,908 B`) |
| `2026-12-07 16.28.14_storyboard.jpg` | 4×2 contact sheet (`reps [1, 5, 7, 8]` bottom+top, `1024×572`) | `127.6 KB` (`130,657 B`) |
| `2026-12-07 16.28.14_telemetry.json` | Auto-crop reps, VBT, sticking points, vel loss, angle, backlight, visibility | `6.0 KB` (`6,130 B`) |
| `2026-12-07 16.28.20_storyboard.jpg` | 4×2 contact sheet (`reps [1, 7, 11, 12]` bottom+top, `1024×754`) | `144.1 KB` (`147,526 B`) |
| `2026-12-07 16.28.20_telemetry.json` | Auto-crop reps, VBT, sticking points, vel loss, angle, backlight, visibility | `8.5 KB` (`8,678 B`) |
| `2026-12-07 16.28.{06,14,20}_context.txt` | Exercise name, camera angle, machine working-set context | `137 B / 135 B / 140 B` |

### Scheme C — `phase2a/inputs/C/` (Telemetry JSON + 5× slowed clip of last 3 reps ±1 s)

| File | Native Window (s) | Encoded Dur (s) | Res | FPS | Frames | Size |
|---|---:|---:|---|---:|---:|---:|
| `2026-12-07 16.28.06_last3_x5.mp4` | `28.720 – 34.094` (`5.374 s`) | `26.883` | `552×1280` | `5.989` | `161` | `0.81 MB` (`851,799 B`) |
| `2026-12-07 16.28.14_last3_x5.mp4` | `27.666 – 37.165` (`9.499 s`) | `47.500` | `552×1280` | `6.000` | `285` | `1.80 MB` (`1,890,422 B`) |
| `2026-12-07 16.28.20_last3_x5.mp4` | `27.948 – 36.959` (`9.011 s`) | `45.075` | `552×1280` | `5.990` | `270` | `1.41 MB` (`1,474,342 B`) |
| `2026-12-07 16.28.{06,14,20}_telemetry.json` | Identical to Scheme B telemetry JSON | — | — | — | — | `7,908 B / 6,130 B / 8,678 B` |
| `note.txt` | `video slowed 5x, divide all times by 5` | — | — | — | — | `39 B` |
| `2026-12-07 16.28.{06,14,20}_context.txt` | Exercise name, camera angle, machine working-set context | — | — | — | — | `137 B / 135 B / 140 B` |

### Scheme D — `phase2a/inputs/D/` (Settled-window clip with MediaPipe Pose skeleton overlay, slowed 5×)

| File | Native Window (s) | Encoded Dur (s) | Res | FPS | Frames | Pose Det % | Size |
|---|---:|---:|---|---:|---:|---:|---:|
| `2026-12-07 16.28.06_skeleton_x5.mp4` | `3.240 – 33.990` (`30.75 s`) | `153.949` | `552×1280` | `5.989` | `922` | `100.0%` | `5.35 MB` (`5,612,326 B`) |
| `2026-12-07 16.28.14_skeleton_x5.mp4` | `9.630 – 37.000` (`27.37 s`) | `137.000` | `552×1280` | `6.000` | `822` | `100.0%` | `5.57 MB` (`5,845,065 B`) |
| `2026-12-07 16.28.20_skeleton_x5.mp4` | `3.370 – 35.960` (`32.59 s`) | `163.105` | `552×1280` | `5.990` | `977` | `99.9%` | `5.45 MB` (`5,719,313 B`) |
| `note.txt` | `video slowed 5x, divide all times by 5` | — | — | — | — | — | `39 B` |
| `2026-12-07 16.28.{06,14,20}_context.txt` | Exercise name, camera angle, machine working-set context | — | — | — | — | — | `137 B / 135 B / 140 B` |

*(Engineering note: `prep_phase2a.py` places `-ss` and `-t` **before** `-i` with `setpts=5*(PTS-STARTPTS)` and asserts the probed output duration matches `5 × native_duration_s`, avoiding an ffmpeg footgun where `-t` after `-i` truncates output to 1× duration.)*

---

## 3. Antigravity Native Video-Viewing Capability Test

- **Tested clip**: `phase2a/inputs/A/2026-12-07 16.28.20_x5.mp4` (`163.105 s`, 5× slowed, `552×1280`, `4.75 MB`) opened directly via the `read_file` tool.
- **Result**: **YES — native `.mp4` video viewing works.** `read_file` decoded the entire `.mp4` into sequential timestamped frames at **1 fps** (`00:00` through `02:42`, 163 frames in a single tool call) directly in multimodal vision context. Because the input clip is slowed 5×, 1 fps sampling delivers an **effective 5 fps** (`0.2 s` real-time step per frame) without any external frame extraction or contact-sheet workaround.
- **Observed content in seconds `00:00`–`00:10`** (corresponding to `0.0–2.0 s` of the settled window, native `3.37–5.37 s`):
  - **Framing**: Low floor-level `side_90` side profile of an athlete on an angled hack-squat machine (grey T-shirt, navy knee-length shorts, white socks, black sneakers with white midsoles; hardwood floor in foreground, mirrors and ceiling ducts in background).
  - **`00:00`–`00:01`** (native `~3.4–3.6 s`): Knees are bent (`~90–110°`), feet flat on the angled footplate, shoulders under the pads and hands gripping the upper handles as the athlete begins extending the legs to press the sled up.
  - **`00:02`–`00:04`** (native `~3.8–4.2 s`): Both knees extend to full lockout (`~180°`), pushing the sled up the diagonal rail; feet remain flat on the lower footplate while the athlete briefly adjusts hand grip on the shoulder-pad handles (`00:02` hand lifts slightly, re-gripped by `00:03–00:04`).
  - **`00:05`–`00:10`** (native `~4.4–5.4 s`): With knees locked straight, the athlete shifts the feet downward so the balls of the feet rest near the lower edge of the footplate with heels extending off the plate (`00:05–00:06`), then holds steady in the starting calf-raise position with neutral ankles (`00:07–00:10`) prior to starting the first rep.
