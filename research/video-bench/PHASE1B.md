# Phase 1b — Automatic Active-Set Detection (Blind Test, Counter Frozen)

## 1. Scope & Counter-Freeze Audit

Phase 1 showed that untrimmed gym clips inflate rep counts and corrupt `first->last` velocity loss because walk-in, sit-down, handle/seat adjustments, and dismount produce false cycles. Phase 1b isolates **one variable only**: automatic active-set window detection (`[start_s, end_s]`) from landmark signals alone, with **no manual timestamps** and **no ground-truth labels** (blind test; raw numbers only, no scoring).

- **New module**: [`scripts/active_set.py`](scripts/active_set.py) (`detect_active_set(...)`).
- **CLI integration**: [`scripts/pose.py`](scripts/pose.py) gains `--auto-crop` (**default: off**).
- **Counter freeze (commit `b950095`)**: `EXERCISES` presets, tracked joints, `build_signal`, `savgol_smooth`, `detect_reps_state_machine`, sticking-point detection, velocity-loss formulas, and static jitter estimation are **unchanged**. Running `pose.py` without `--auto-crop` reproduces Phase 1 Run 2 `telemetry`, `reps`, and `jitter` bit-for-bit.
- **How `active_set.py` works (landmarks only)**:
  1. **Settled-in-station anchor**: computes visibility-weighted `mid_hip`, `mid_shoulder`, and normalized `torso_len(t)` at both fine (`0.45 s` Savitzky-Golay) and macro (`2.5 s` rolling median, removing rep-frequency torso travel on hack squat / squat) scales. Selects the highest-scoring active-and-macro-stable core window to define the reference working posture and derives adaptive posture thresholds (`hip_dev`, `sh_dev`, `torso_dev`, `body_speed`) from the core window's 90th-percentile scatter.
  2. **Settled-segment cycle extraction**: extracts candidate `trough -> peak -> trough` cycles strictly inside contiguous settled segments using settled-only `working_range`, and trims flat velocity tails to identify each cycle's active motion interval `[act_start_s, act_end_s]`.
  3. **Run grouping & fatigue-safe edge trimming**: splits settled cycles into runs only across unsettled breaks or **sustained quiet rest** (`> max_rest_s`, `3.5–4.5 s` where centered `1.0 s` signal range stays `<= max(0.28 * working_range, 0.70 * min_abs_rom)` so slow eccentrics or missed sub-peaks never split a set). Scores runs by cycle count and amplitude/period/operating-band consistency, then trims clear non-working boundary outliers (operating-band shifts, `>2.0x` amplitude spikes, tiny/brief setup twitches) while preserving slower or moderately shortened fatiguing final reps.
  4. **Confidence scoring**: combines tracked-signal visibility inside the crop, cycle regularity (amplitude/period/band IQR ratios), in-crop posture stability, and cycle count into a `[0, 1]` score and tier (`high` / `medium` / `low`) with explicit diagnostic reasons.

### Commands Run

Same per-exercise presets as Phase 1 Run 2, plus `--auto-crop`, followed by `collage.py` on each cropped result:

```bash
PY=research/video-bench/.venv/bin/python
S=research/video-bench/scripts

"$PY" "$S/pose.py" "video/2026-12-07 16.28.06.mp4" --exercise hip_adduction --auto-crop && "$PY" "$S/collage.py" "video/2026-12-07 16.28.06.mp4"
"$PY" "$S/pose.py" "video/2026-12-07 16.28.11.mp4" --exercise seated_row    --auto-crop && "$PY" "$S/collage.py" "video/2026-12-07 16.28.11.mp4"
"$PY" "$S/pose.py" "video/2026-12-07 16.28.14.mp4" --exercise chest_press   --auto-crop && "$PY" "$S/collage.py" "video/2026-12-07 16.28.14.mp4"
"$PY" "$S/pose.py" "video/2026-12-07 16.28.17.mp4" --exercise bicep_curl    --auto-crop && "$PY" "$S/collage.py" "video/2026-12-07 16.28.17.mp4"
"$PY" "$S/pose.py" "video/2026-12-07 16.28.20.mp4" --exercise calf_raise    --auto-crop && "$PY" "$S/collage.py" "video/2026-12-07 16.28.20.mp4"
```

## 2. Raw Comparison: Phase 1 (No Crop) vs Phase 1b (`--auto-crop`)

Raw numbers only (blind test, unscored).

| File | Dur (s) | Preset / Signal | Detected Crop `[start_s, end_s]` (lead / tail trimmed) | Raw Reps (Phase 1 -> Auto-Crop) | Sticking Points (Phase 1 -> Auto-Crop) | Vel Loss `1->N` (Phase 1 -> Auto-Crop) | Vel Loss `best->N` (Phase 1 -> Auto-Crop) | Crop Confidence (score) | Collage (reps / size / KB) |
|---|---:|---|---|---:|---|---:|---:|---|---|
| `2026-12-07 16.28.06.mp4` | 34.09 | `hip_adduction` / `knee_spread` | **`6.612 – 33.994 s`** (`6.61 s` / `0.07 s`) | `13` -> **`11`** | reps `4, 6, 8` (3 ev) -> rep **`6`** (1 ev) | `17.3%` -> **`71.4%`** | `71.4%` -> **`71.4%`** | **`high`** (`0.740`) | `[1, 6, 10, 11]` / `1024×1044` / `161.3 KB` |
| `2026-12-07 16.28.11.mp4` | 41.20 | `seated_row` / `elbow_angle` | **`6.399 – 38.197 s`** (`6.40 s` / `2.97 s`) | `30` -> **`23`** | rep `6` (1 ev) -> rep **`1`** (1 ev) | `20.2%` -> **`68.2%`** | `66.2%` -> **`98.5%`** | **`low`** (`0.111`) | `[1, 12, 22, 23]` / `912×1200` / `158.7 KB` |
| `2026-12-07 16.28.14.mp4` | 37.17 | `chest_press` / `wrist_y` | **`18.399 – 36.999 s`** (`18.40 s` / `0.13 s`) | `13` -> **`8`** | reps `4, 12` (2 ev) -> rep **`7`** (1 ev) | `20.6%` -> **`11.6%`** | `20.6%` -> **`11.6%`** | **`high`** (`0.900`) | `[1, 5, 7, 8]` / `1024×572` / `127.6 KB` |
| `2026-12-07 16.28.17.mp4` | 62.76 | `bicep_curl` / `wrist_y` | **`11.266 – 55.063 s`** (`11.27 s` / `7.67 s`) | `20` -> **`12`** | reps `2, 5, 7, 8, 11` (7 ev) -> reps **`1, 3, 4, 7`** (6 ev) | `-46.1%` -> **`-22.9%`** | `0.0%` -> **`43.9%`** | **`low`** (`0.449`) | `[1, 7, 11, 12]` / `1024×948` / `212.3 KB` |
| `2026-12-07 16.28.20.mp4` | 38.90 | `calf_raise` / `heel_y` | **`9.282 – 35.959 s`** (`9.28 s` / `2.90 s`) | `14` -> **`12`** | rep `13` (2 ev) -> rep **`12`** (2 ev) | `-78.5%` -> **`54.3%`** | `0.0%` -> **`69.8%`** | **`high`** (`0.925`) | `[1, 7, 11, 12]` / `1024×754` / `144.1 KB` |

## 3. Per-Video Crop Diagnostics & Confidence Rationale

### `2026-12-07 16.28.06.mp4` (`hip_adduction` / `knee_spread`)
- **Window**: `6.612 – 33.994 s` (settled posture detected `3.24 – 33.99 s`; first active cycle begins at `6.85 s`, trimming `6.61 s` of sit-down/setup and `0.07 s` at clip end).
- **Metrics**: `11` reps (down from `13`), sticking point on rep `6` (`1` event), velocity loss `71.4%` (`1->N`) and `71.4%` (`best->N`), static jitter `1.54 px`.
- **Confidence**: **`high` (`0.740`)** — clean landmark visibility (`mean sig_vis=0.87`, `tracked_joint=0.969`), `100%` in-crop posture stability, single contiguous run of `12` candidate cycles. Note moderate internal cycle irregularity (`regularity=0.53`, `rom_iqr/med=0.56`, `dur_iqr/med=1.04`) driven by right-knee partial occlusion behind the weight stack; also, because the video ends immediately after the last cycle (`33.89 s`), there is no sustained post-set rest to verify a hard tail cutoff.

### `2026-12-07 16.28.11.mp4` (`seated_row` / `elbow_angle`)
- **Window**: `6.399 – 38.197 s` (settled segments `3.47–4.43 s` and `5.00–40.50 s`; walk-in `0–5 s` excluded by posture anchor; two trailing dismount cycles at `39.10 s` and `40.06 s` trimmed via `operating_band_shift` and `extremum_band_jump`).
- **Metrics**: `23` reps (down from `30`), sticking point on rep `1` (`1` event), velocity loss `68.2%` (`1->N`) and `98.5%` (`best->N`), static jitter `0.23 px`.
- **Confidence**: **`low` (`0.111`)** — hips and shoulders remain `>0.99` visible so the seated window itself is cleanly separated from walk-in/stand-up (`settled_frac=1.00`), but the tracked `elbow_angle` signal has severe wrist occlusion (`mean sig_vis=0.049`, rear view + harsh backlight) and high cycle dispersion (`rom_iqr/med=0.78`, `band_spread=0.77`). Cropping removes walk-in/dismount artifacts, but cannot fix double-counting caused by occluded wrists inside the working set.

### `2026-12-07 16.28.14.mp4` (`chest_press` / `wrist_y`)
- **Window**: `18.399 – 36.999 s` (settled segments `6.37–8.90 s` and `9.63–37.00 s`; walk-in `0–6.4 s` rejected by posture anchor, seated handle/seat adjustments `6.4–13.6 s` separated from the working set by a `>3.5 s` quiet rest plateau `13.6–18.5 s`, and one tiny leading ripple at `17.07 s` trimmed via `tiny_rom`).
- **Metrics**: `8` reps (down from `13`), sticking point on rep `7` (`1` event), velocity loss `11.6%` (`1->N`) and `11.6%` (`best->N`), static jitter `1.07 px`.
- **Confidence**: **`high` (`0.900`)** — very clean visibility (`mean sig_vis=0.983`), `100%` posture stability, high cycle regularity (`0.82`, `rom_iqr/med=0.13`, `band_spread=0.15`), and crisp separation from the pre-set quiet rest.

### `2026-12-07 16.28.17.mp4` (`bicep_curl` / `wrist_y`)
- **Window**: `11.266 – 55.063 s` (settled segments `9.40–55.06 s` and `55.63–56.83 s`; posture anchor cleanly excluded `0–9.4 s` walk-in/dumbbell pickup and `55.1–62.8 s` dumbbell drop/stand-up; one tiny leading cycle at `10.13 s` trimmed via `tiny_rom`).
- **Metrics**: `12` reps (down from `20`), sticking points on reps `1, 3, 4, 7` (`6` events), velocity loss `-22.9%` (`1->N`) and `43.9%` (`best->N`), static jitter `5.04 px`.
- **Confidence**: **`low` (`0.449`)** — sits right on the `0.45` low/medium boundary. Posture stability (`0.994`) and cycle regularity (`0.74`, `rom_iqr/med=0.27`, `band_spread=0.22`) are strong, so the macro boundaries are well-anchored; confidence is appropriately penalized to `low` because low floor-angle thigh occlusion degrades wrist visibility (`mean sig_vis=0.436`, static jitter `5.04 px`), which also leaves rep 1's bottom-turnaround velocity artificially slow (`-22.9%` `1->N` vs `43.9%` `best->N`).

### `2026-12-07 16.28.20.mp4` (`calf_raise` / `heel_y`)
- **Window**: `9.282 – 35.959 s` (settled segment `3.37–35.96 s`; mount `0–3.4 s` and dismount `36.0–38.9 s` excluded by adaptive posture thresholds allowing periodic sled travel `hip_dev<=0.387, sh_dev<=0.310`; leading band-shifted cycle at `3.64 s` trimmed via `operating_band_shift`).
- **Metrics**: `12` reps (down from `14`), sticking point on rep `12` (`2` events), velocity loss `54.3%` (`1->N`) and `69.8%` (`best->N`, flipping from Phase 1's corrupted `-78.5%` / `0.0%`), static jitter `0.99 px`.
- **Confidence**: **`high` (`0.925`)** — clean visibility (`mean sig_vis=0.859`), `100%` posture stability, and razor-sharp cycle regularity (`0.86`, `rom_iqr/med=0.10`, `dur_iqr/med=0.06`). **Caveat on tail boundary**: the settled segment extends to `35.96 s` (the start of sled-lock/tiptoe rise before step-out at `36.0+ s`), causing rep 12 (`33.26 -> 35.96 s`) to merge the lockout hold + sled-unhook rise into a `2371 ms` concentric with `2` sticking points.

## 4. Failure Modes of the Auto-Crop Logic

1. **Lockout-hold + dismount merge at set tail (observed on `16.28.20`)**: When an athlete finishes the final rep at top lockout, pauses briefly to rack/lock safety handles, and then rises slightly further as dismount begins (before hip/shoulder displacement crosses the adaptive threshold), the trailing `end_s` can capture that post-lockout rise. Because `pose.py`'s frozen hysteresis counter sees a higher peak without an intervening trough, it stretches the final rep's concentric duration and injects false sticking points.
2. **Severe limb occlusion decouples posture stability from signal quality (observed on `16.28.11`, `16.28.17`)**: Hip and shoulder landmarks stay `>0.98` visible even from rear or floor-level angles, so the posture anchor still locates the seated period reliably; however, when the tracked limb is occluded (`sig_vis < 0.5`), noisy pseudo-cycles inside the set reduce cycle-regularity confidence and make leading/trailing cycle boundaries ambiguous.
3. **Clips without post-set rest or with abrupt cutoffs (observed on `16.28.06`, `16.28.14`)**: When recording stops immediately at the end of the last rep, there is no dismount shift or sustained quiet tail to confirm the end boundary independently.
4. **Long intra-set rest-pause / heavy singles**: The sustained-quiet-rest splitter (`max_rest_s = 3.5–4.5 s`) assumes working reps are separated by `< 3.5–4.5 s` of stillness. Rest-pause sets, cluster sets, or heavy barbell singles with `>= 5 s` pauses between reps will be split into multiple runs, keeping only the highest-scoring sub-run.
5. **Multiple sets or long warm-up runs in a single clip**: If a single video contains two full working sets (or a long regular warm-up run followed by a shorter heavy working set), the run scorer selects only the single highest-scoring run (`count * regularity`), discarding the other set.
6. **Very short sets (1–2 reps) or non-stationary camera**: A 1–2 rep set has weak periodicity and no IQR regularity signal, risking fallback to the full settled segment or mis-selection if a 3-cycle setup adjustment precedes it. Handheld camera panning shifts `mid_hip`/`mid_shoulder` in image coordinates and can falsely trigger unsettled breaks.

## 5. Recommendations for Future Counter Improvements (Not Implemented — Counter Frozen)

Per Phase 1b rules, **no changes** were made to the counter in `pose.py`. Observed counter-level improvements to evaluate in Phase 2 (after unblinding):

1. **Enforce visibility gating / pre-set camera check**: Reject or flag sets when `mean_sig_vis < 0.65` (`16.28.11` rear-view row at `0.05`, `16.28.17` floor-angle curl at `0.44`) before trusting rep count or VBT metrics.
2. **Lockout-plateau termination on the final rep**: Trim sustained top-of-ROM flat holds (e.g. racking/locking a sled) before finalizing a trailing `RISING` peak so a post-rep rack rise does not inflate final-rep `concentric_ms` and sticking points (`16.28.20` rep 12).
3. **Bilateral occlusion fallback for `knee_spread`**: In `16.28.06`, partial weight-stack occlusion of the right leg introduces sub-cycle irregularity in `|lk_x - rk_x|`; tracking the unoccluded single knee's lateral displacement relative to mid-hip could stabilize the waveform when one knee is occluded.
4. **Bottom-turnaround occlusion smoothing for `wrist_y`**: In `16.28.17`, wrists disappear behind the thighs at the bottom of each curl, distorting early-concentric velocity and creating false sticking points on reps 1, 3, 4, 7.
