# Architecture

## AI coach (`backend/app/coach/`)

An optional AI coach built on the Anthropic API (default model `claude-sonnet-5-5`).
It speaks **only during rest between sets**, in 1–2 sentences, and **is silent by default**.
It builds on the rule-based progression suggestion (`compute_progression`) and must not
contradict it without a visible reason (RPE 10, rep drop, something the owner said).
The coach never writes workout data: answer options may carry a `prefill` action that the
frontend only copies into the next set's input fields.

### Modules

| File | Role |
|------|------|
| `models.py` | `CoachMessage`, `CoachReview` documents (new collections only) |
| `schemas.py` | request/response models |
| `routes.py` | API under `/api/coach`, auth via `get_current_user`, per-user isolation |
| `context.py` | collects workout, plan (version of the workout), last ~5 sessions per exercise/superset, rule-based suggestion, in-workout conversation, last 3 "feel" answers, user language |
| `prompts.py` | English system prompt (cached with `cache_control`), tool schemas for tip / review |
| `llm.py` | async Anthropic client, timeout, max 1 retry (SDK, 429/5xx/529), forced tool use; any error returns `None` |

### Environment

| Variable | Default | Meaning |
|----------|---------|---------|
| `ANTHROPIC_API_KEY` | empty | empty = coach disabled |
| `COACH_MODEL` | `claude-sonnet-5-5` | model id |
| `COACH_MAX_TIPS_PER_WORKOUT` | `6` | spoken coach messages per workout |
| `COACH_TIMEOUT_SECONDS` | `20` | API call timeout |

### Collections (new)

- `coach_messages` — `user_id`, `workout_id` (null for pre-workout notes), `program_id`,
  `source_workout_id`, `last_set_id`, `kind` (`pre_workout|tip|question|review|reply`),
  `role` (`coach|user`), `text`, `options[{label, action?}]`, `chosen_option`, `created_at`,
  `usage{input_tokens, output_tokens, cache_read, cache_creation}`.
- `coach_reviews` — `user_id`, `workout_id` (unique per user), `bullets[{type, text}]`,
  `feel` (`drained|ok|more|null`), `created_at`, `usage`.

- `coach_calls` — one row per coach request that decided "call the model or not":
  `user_id`, `workout_id|null`, `program_id|null`, `endpoint` (`tip|reply|review|pre_workout`),
  `outcome` (`said|silent|error|limit|disabled|cached`), `usage` (zeros without a model call),
  `duration_ms`, `error_type` (exception class name only), `created_at`. No prompts or answers.

Existing collections are not modified; no migrations.

### Endpoints

All under `/api/coach`, authenticated.

- `GET /status` → `{enabled}`
- `POST /workouts/{id}/tip` `{exercise_id | superset_group, last_set_id}` → message or `204` with `X-Coach-Outcome: silent|error|limit|disabled`
- `POST /messages/{id}/reply` `{option_index}` or `{text}` → `{reply, coach_reply|null}`
- `GET /workouts/{id}/messages` → conversation
- `POST /workouts/{id}/review` (after finish, idempotent), `GET …/review`, `PUT …/review/feel`
- `GET /pre-workout?program_id=` → one note or `204` (cached per last workout of the program)
- `GET /usage?days=30` → `total`/`by_kind` (model calls incl. silent/failed), `by_outcome`, `cost_usd` estimate (prices in `config.py`)

### Failure behaviour

Without `ANTHROPIC_API_KEY`, no Anthropic client is ever created: `status` returns
`enabled=false` and tip / review / pre-workout answer `204`. On API error, timeout, invalid
model output, `silent=true` or the per-workout limit, tip answers `204` and nothing is saved;
a review failure is not saved either, so it can be retried. The workout flow is never affected.
The API key is never logged (only the exception type is).
