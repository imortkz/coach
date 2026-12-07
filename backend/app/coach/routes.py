"""AI coach API routes. Every failure mode of the model degrades to 204 No Content."""

import json
import logging
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pymongo.errors import DuplicateKeyError

from app import config
from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.coach import context, llm, prompts
from app.coach.models import CoachCall, CoachMessage, CoachOption, CoachReview, PrefillAction, ReviewBullet, Usage
from app.coach.schemas import (
    CoachMessageRead,
    CoachStatus,
    FeelUpdate,
    ReplyRequest,
    ReplyResponse,
    ReviewRead,
    CallStats,
    TipRequest,
    UsageResponse,
    UsageTotals,
)
from app.programs.models import Program
from app.workouts.models import Workout

logger = logging.getLogger("gymcoach.coach")

router = APIRouter(prefix="/coach", tags=["coach"])

MAX_TEXT_CHARS = 300
MAX_BULLET_CHARS = 200
# Sonnet 5.5 adaptive thinking spends the output budget before the JSON: at 800 tokens
# 9 of 12 real reviews were cut (stop_reason=max_tokens); 2500 fit all of them (max ~1.3k).
REVIEW_MAX_TOKENS = 2500
COACH_SPEECH_KINDS = ["tip", "question", "reply"]


OUTCOME_HEADER = "X-Coach-Outcome"

# Sonnet 5.5 occasionally leaks a JSON/token fragment after the last sentence
# ("...пойдёт.moved", "...17.5.}"): seen in 3 of ~180 answers. Cut it off.
_TAIL_JUNK = re.compile(r"(?<=[.!?…])\s*(?:[A-Za-z]+|[}\]\"]+)\s*$")


def _clean_text(text: str) -> str:
    return _TAIL_JUNK.sub("", text.strip()).strip()


def _no_content(outcome: str) -> Response:
    """204 + a hint for the UI why the coach said nothing: silent|error|limit|disabled."""
    return Response(status_code=204, headers={OUTCOME_HEADER: outcome})


async def _log_call(
    user: User,
    endpoint: str,
    outcome: str,
    *,
    workout_id: str | None = None,
    program_id: str | None = None,
    result: llm.LLMResult | None = None,
) -> None:
    """Record one coach request. Never raises: accounting must not break the app."""
    try:
        await CoachCall(
            user_id=user.id,
            workout_id=workout_id,
            program_id=program_id,
            endpoint=endpoint,
            outcome=outcome,
            usage=result.usage if result else Usage(),
            duration_ms=result.duration_ms if result else 0,
            error_type=result.error_type if result else None,
        ).insert()
    except Exception:  # noqa: BLE001
        logger.warning("coach: failed to record call")


def _msg_read(m: CoachMessage) -> CoachMessageRead:
    return CoachMessageRead(
        id=m.id,
        workout_id=m.workout_id,
        program_id=m.program_id,
        kind=m.kind,
        role=m.role,
        text=m.text,
        options=m.options,
        chosen_option=m.chosen_option,
        created_at=m.created_at,
    )


def _review_read(r: CoachReview) -> ReviewRead:
    return ReviewRead(id=r.id, workout_id=r.workout_id, bullets=r.bullets, feel=r.feel, created_at=r.created_at)


def _dump(ctx: dict) -> str:
    return json.dumps(ctx, ensure_ascii=False, default=str, separators=(",", ":"))


async def _owned_workout(workout_id: str, user: User) -> Workout:
    workout = await Workout.get(workout_id)
    if not workout or workout.user_id != user.id:
        raise HTTPException(status_code=404, detail="Workout not found")
    return workout


def _reference_weights(workout: Workout) -> dict[str, float]:
    """Latest non-warmup weight per exercise in this workout — the sanity anchor for prefill."""
    ref: dict[str, float] = {}
    for s in sorted(workout.sets, key=lambda s: s.logged_at):
        if not s.is_warmup and s.weight_kg is not None:
            ref[s.exercise_id] = s.weight_kg
    return ref


async def _reference_weights_with_history(workout: Workout, user_id: str) -> dict[str, float]:
    """`_reference_weights` plus an anchor for plan exercises with no work set logged yet
    (the next exercise, a superset partner): its last work weight from the newest finished
    workout, else the plan target. Without this a prefill for an exercise the owner has not
    started yet was always dropped."""
    ref = _reference_weights(workout)
    program = await Program.get(workout.program_id) if workout.program_id else None
    for pe in context._plan_exercises(program, workout.program_version):
        eid = pe.exercise_id
        if eid in ref:
            continue
        last = await Workout.find_one(
            {"user_id": user_id, "completed_at": {"$ne": None}, "sets.exercise_id": eid, "_id": {"$ne": workout.id}},
            sort=[("completed_at", -1)],
        )
        weights = [
            s.weight_kg
            for s in sorted(last.sets, key=lambda s: s.logged_at)
            if s.exercise_id == eid and not s.is_warmup and s.weight_kg is not None
        ] if last else []
        if weights:
            ref[eid] = weights[-1]
            continue
        targets = [ps.target_weight_kg for ps in pe.sets if not ps.is_warmup and ps.target_weight_kg is not None]
        if targets:
            ref[eid] = targets[-1]
    return ref


def _clean_action(raw, ref: dict[str, float]) -> PrefillAction | None:
    """Keep a prefill action only if it targets a known exercise with a sane number."""
    if not isinstance(raw, dict) or raw.get("type") != "prefill":
        return None
    eid = raw.get("exercise_id")
    if eid not in ref:
        return None
    weight, reps = raw.get("weight_kg"), raw.get("reps")
    if weight is None and reps is None:
        return None
    try:
        if weight is not None:
            weight = float(weight)
            if weight < 0 or abs(weight - ref[eid]) > max(ref[eid] * 0.3, 10):
                return None
        if reps is not None:
            reps = int(reps)
            if not 1 <= reps <= 100:
                return None
    except (TypeError, ValueError):
        return None
    return PrefillAction(exercise_id=eid, weight_kg=weight, reps=reps)


def _parse_say(data: dict, ref: dict[str, float], kind_override: str | None = None) -> tuple[str, str, list[CoachOption]] | None:
    """Validate the model output. None = stay silent."""
    if data.get("silent", True):
        return None
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    text = _clean_text(text)[:MAX_TEXT_CHARS]
    if not text:
        return None
    if data.get("kind") == "ack" and kind_override is None:
        return "ack", text, []  # a quiet "on plan" line: no buttons
    kind = data.get("kind") if data.get("kind") in ("tip", "question") else "tip"
    options: list[CoachOption] = []
    for opt in (data.get("options") or [])[:2]:
        if isinstance(opt, dict) and isinstance(opt.get("label"), str) and opt["label"].strip():
            options.append(CoachOption(label=opt["label"].strip()[:60], action=_clean_action(opt.get("action"), ref)))
    if kind_override == "reply":
        # An answer to a free-text reply is not a question: keep only actionable prefill buttons.
        return "reply", text, [o for o in options if o.action][:2]
    if kind == "question" and len(options) != 2:
        kind, options = "tip", []  # a question needs both buttons, otherwise it is just a tip
    if kind == "tip":
        options = []
    if kind_override:
        kind = kind_override
        if kind in ("pre_workout",):
            options = []
    return kind, text, options


@router.get("/status", response_model=CoachStatus)
async def coach_status(current_user: User = Depends(get_current_user)):
    return CoachStatus(enabled=llm.is_enabled())


@router.post("/workouts/{workout_id}/tip", response_model=CoachMessageRead)
async def coach_tip(
    workout_id: str,
    data: TipRequest,
    current_user: User = Depends(get_current_user),
):
    """Called by the frontend when a rest period starts. 204 = coach stays silent."""
    if not llm.is_enabled():
        await _log_call(current_user, "tip", "disabled", workout_id=workout_id)
        return _no_content("disabled")
    workout = await _owned_workout(workout_id, current_user)
    if workout.completed_at is not None:
        return _no_content("disabled")
    if not any(s.id == data.last_set_id for s in workout.sets):
        raise HTTPException(status_code=404, detail="Set not found")

    # Idempotent per set: a double-fired rest start returns the same tip.
    existing = await CoachMessage.find_one(
        {"user_id": current_user.id, "workout_id": workout_id, "role": "coach", "last_set_id": data.last_set_id}
    )
    if existing:
        await _log_call(current_user, "tip", "cached", workout_id=workout_id)
        return _msg_read(existing)

    used = await CoachMessage.find(
        {"user_id": current_user.id, "workout_id": workout_id, "role": "coach", "kind": {"$in": COACH_SPEECH_KINDS}}
    ).count()
    if used >= config.COACH_MAX_TIPS_PER_WORKOUT:
        await _log_call(current_user, "tip", "limit", workout_id=workout_id)
        return _no_content("limit")

    ctx = await context.build_tip_context(
        workout, current_user.id, data.last_set_id, data.exercise_id, data.superset_group
    )
    result = await llm.generate(prompts.SYSTEM_PROMPT, _dump(ctx), prompts.TIP_TOOL)
    if result.data is None:
        await _log_call(current_user, "tip", "error", workout_id=workout_id, result=result)
        return _no_content("error")
    parsed = _parse_say(result.data, await _reference_weights_with_history(workout, current_user.id))
    if parsed is None:
        await _log_call(current_user, "tip", "silent", workout_id=workout_id, result=result)
        return _no_content("silent")
    kind, text, options = parsed
    message = CoachMessage(
        user_id=current_user.id,
        workout_id=workout_id,
        last_set_id=data.last_set_id,
        kind=kind,
        role="coach",
        text=text,
        options=options,
        usage=result.usage,
    )
    await message.insert()
    await _log_call(current_user, "tip", "ack" if kind == "ack" else "said", workout_id=workout_id, result=result)
    return _msg_read(message)


@router.get("/workouts/{workout_id}/messages", response_model=list[CoachMessageRead])
async def list_messages(workout_id: str, current_user: User = Depends(get_current_user)):
    await _owned_workout(workout_id, current_user)
    messages = (
        await CoachMessage.find({"user_id": current_user.id, "workout_id": workout_id})
        .sort([("created_at", 1)])
        .to_list()
    )
    return [_msg_read(m) for m in messages]


@router.post("/messages/{message_id}/reply", response_model=ReplyResponse)
async def reply_to_message(
    message_id: str,
    data: ReplyRequest,
    current_user: User = Depends(get_current_user),
):
    """Owner answers a coach message by option button or free text."""
    message = await CoachMessage.get(message_id)
    if not message or message.user_id != current_user.id or message.role != "coach":
        raise HTTPException(status_code=404, detail="Message not found")

    if data.option_index is not None:
        if not 0 <= data.option_index < len(message.options):
            raise HTTPException(status_code=422, detail="option_index out of range")
        if message.chosen_option is not None:
            raise HTTPException(status_code=409, detail="Already answered")
        message.chosen_option = data.option_index
        await message.save()
        text = message.options[data.option_index].label
    else:
        text = data.text.strip()[:500]

    reply = CoachMessage(
        user_id=current_user.id,
        workout_id=message.workout_id,
        program_id=message.program_id,
        kind="reply",
        role="user",
        text=text,
    )
    await reply.insert()

    coach_reply = None
    if data.text is not None:
        coach_reply = await _coach_answer_text(message, reply, current_user)
    return ReplyResponse(reply=_msg_read(reply), coach_reply=_msg_read(coach_reply) if coach_reply else None)


async def _coach_answer_text(question: CoachMessage, owner_reply: CoachMessage, user: User) -> CoachMessage | None:
    """Optional one-line coach answer to a free-text reply; None = silence."""
    if not question.workout_id:
        return None
    if not llm.is_enabled():
        await _log_call(user, "reply", "disabled", workout_id=question.workout_id)
        return None
    workout = await Workout.get(question.workout_id)
    if not workout or workout.user_id != user.id or workout.completed_at is not None:
        return None
    used = await CoachMessage.find(
        {"user_id": user.id, "workout_id": workout.id, "role": "coach", "kind": {"$in": COACH_SPEECH_KINDS}}
    ).count()
    if used >= config.COACH_MAX_TIPS_PER_WORKOUT:
        await _log_call(user, "reply", "limit", workout_id=workout.id)
        return None
    ctx = await context._reply_context(workout, user.id)
    ctx["replying_to"] = {"kind": question.kind, "text": question.text}
    ctx["owner_reply"] = owner_reply.text
    result = await llm.generate(prompts.SYSTEM_PROMPT + prompts.REPLY_ADDENDUM, _dump(ctx), prompts.TIP_TOOL)
    if result.data is None:
        await _log_call(user, "reply", "error", workout_id=workout.id, result=result)
        return None
    parsed = _parse_say(result.data, await _reference_weights_with_history(workout, user.id), kind_override="reply")
    if parsed is None:
        await _log_call(user, "reply", "silent", workout_id=workout.id, result=result)
        return None
    _, text, options = parsed
    answer = CoachMessage(
        user_id=user.id,
        workout_id=workout.id,
        kind="reply",
        role="coach",
        text=text,
        options=options[:2],
        usage=result.usage,
    )
    await answer.insert()
    await _log_call(user, "reply", "said", workout_id=workout.id, result=result)
    return answer


# --- Review ---


@router.post("/workouts/{workout_id}/review", response_model=ReviewRead)
async def create_review(workout_id: str, current_user: User = Depends(get_current_user)):
    """Post-workout review. Idempotent: an existing review is returned as is."""
    workout = await _owned_workout(workout_id, current_user)
    existing = await CoachReview.find_one({"user_id": current_user.id, "workout_id": workout_id})
    if existing:
        await _log_call(current_user, "review", "cached", workout_id=workout_id)
        return _review_read(existing)
    if not llm.is_enabled():
        await _log_call(current_user, "review", "disabled", workout_id=workout_id)
        return _no_content("disabled")
    if workout.completed_at is None:
        raise HTTPException(status_code=409, detail="Workout is not finished")
    if not workout.sets:
        return _no_content("disabled")

    ctx = await context.build_review_context(workout, current_user.id)
    result = await llm.generate(
        prompts.SYSTEM_PROMPT + prompts.REVIEW_PROMPT_ADDENDUM, _dump(ctx), prompts.REVIEW_TOOL, max_tokens=REVIEW_MAX_TOKENS
    )
    if result.data is None:
        await _log_call(current_user, "review", "error", workout_id=workout_id, result=result)
        return _no_content("error")
    bullets = []
    for b in result.data.get("bullets") or []:
        if isinstance(b, dict) and b.get("type") in ("good", "warn", "next") and isinstance(b.get("text"), str) and b["text"].strip():
            bullets.append(ReviewBullet(type=b["type"], text=_clean_text(b["text"])[:MAX_BULLET_CHARS]))
    bullets = bullets[:4]
    if len(bullets) < 2:
        await _log_call(current_user, "review", "silent", workout_id=workout_id, result=result)
        return _no_content("silent")

    review = CoachReview(user_id=current_user.id, workout_id=workout_id, bullets=bullets, usage=result.usage)
    try:
        await review.insert()
    except DuplicateKeyError:  # concurrent request won the race
        review = await CoachReview.find_one({"user_id": current_user.id, "workout_id": workout_id})
    await _log_call(current_user, "review", "said", workout_id=workout_id, result=result)
    return _review_read(review)


@router.get("/workouts/{workout_id}/review", response_model=ReviewRead)
async def get_review(workout_id: str, current_user: User = Depends(get_current_user)):
    await _owned_workout(workout_id, current_user)
    review = await CoachReview.find_one({"user_id": current_user.id, "workout_id": workout_id})
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    return _review_read(review)


@router.put("/workouts/{workout_id}/review/feel", response_model=ReviewRead)
async def set_feel(workout_id: str, data: FeelUpdate, current_user: User = Depends(get_current_user)):
    await _owned_workout(workout_id, current_user)
    review = await CoachReview.find_one({"user_id": current_user.id, "workout_id": workout_id})
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    review.feel = data.feel
    await review.save()
    return _review_read(review)


# --- Pre-workout note ---


@router.get("/pre-workout", response_model=CoachMessageRead)
async def pre_workout(program_id: str = Query(...), current_user: User = Depends(get_current_user)):
    """One note based on the previous session of this program, or 204."""
    program = await Program.get(program_id)
    if not program or program.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Program not found")
    if not llm.is_enabled():
        await _log_call(current_user, "pre_workout", "disabled", program_id=program.id)
        return _no_content("disabled")

    # Workouts reference the program row id they started from; include every
    # version row of the same lineage so edits do not hide previous sessions.
    rows = await Program.find({"user_id": current_user.id, "program_id": program.program_id}).to_list()
    ids = list({program.id, *(r.id for r in rows)})
    last = await Workout.find_one(
        {"user_id": current_user.id, "completed_at": {"$ne": None}, "program_id": {"$in": ids}},
        sort=[("completed_at", -1)],
    )
    if last is None:
        return _no_content("disabled")

    cached = await CoachMessage.find_one(
        {"user_id": current_user.id, "kind": "pre_workout", "program_id": program.id, "source_workout_id": last.id}
    )
    if cached:  # an empty text is a cached "nothing to say"
        await _log_call(current_user, "pre_workout", "cached", program_id=program.id)
        return _msg_read(cached) if cached.text else _no_content("silent")

    ctx = await context.build_pre_workout_context(program, last, current_user.id)
    result = await llm.generate(prompts.SYSTEM_PROMPT + prompts.PRE_WORKOUT_ADDENDUM, _dump(ctx), prompts.TIP_TOOL)
    if result.data is None:  # not cached: retry next time
        await _log_call(current_user, "pre_workout", "error", program_id=program.id, result=result)
        return _no_content("error")
    parsed = _parse_say(result.data, {}, kind_override="pre_workout")
    message = CoachMessage(
        user_id=current_user.id,
        program_id=program.id,
        source_workout_id=last.id,
        kind="pre_workout",
        role="coach",
        text=parsed[1] if parsed else "",
        usage=result.usage,
    )
    await message.insert()
    await _log_call(current_user, "pre_workout", "said" if message.text else "silent", program_id=program.id, result=result)
    return _msg_read(message) if message.text else _no_content("silent")


# --- Usage ---


def _cost_usd(u) -> float:
    return (
        u.input_tokens * config.COACH_PRICE_INPUT_PER_MTOK
        + u.output_tokens * config.COACH_PRICE_OUTPUT_PER_MTOK
        + u.cache_creation * config.COACH_PRICE_CACHE_WRITE_PER_MTOK
        + u.cache_read * config.COACH_PRICE_CACHE_READ_PER_MTOK
    ) / 1_000_000


@router.get("/usage", response_model=UsageResponse)
async def coach_usage(days: int = Query(30, ge=1, le=365), current_user: User = Depends(get_current_user)):
    """Model usage from CoachCall (every request, incl. silent/failed ones).

    `total` / `by_kind` count calls that reached the model (said + silent + error);
    `by_outcome` counts every request (cached/limit/disabled have zero tokens).
    Messages/reviews saved before CoachCall existed are still counted, so history
    is not lost. Cost is an estimate from the config price constants."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    total = UsageTotals()
    by_kind: dict[str, UsageTotals] = {}
    by_outcome: dict[str, CallStats] = {}

    def add_usage(kind: str, u) -> None:
        for acc in (total, by_kind.setdefault(kind, UsageTotals())):
            acc.calls += 1
            acc.input_tokens += u.input_tokens
            acc.output_tokens += u.output_tokens
            acc.cache_read += u.cache_read
            acc.cache_creation += u.cache_creation

    def add_outcome(outcome: str, u) -> None:
        acc = by_outcome.setdefault(outcome, CallStats())
        acc.calls += 1
        acc.input_tokens += u.input_tokens
        acc.output_tokens += u.output_tokens
        acc.cache_read += u.cache_read
        acc.cache_creation += u.cache_creation
        acc.cost_usd += _cost_usd(u)

    calls = await CoachCall.find({"user_id": current_user.id, "created_at": {"$gte": since}}).to_list()
    for c in calls:
        add_outcome(c.outcome, c.usage)
        if c.outcome in ("said", "ack", "silent", "error"):
            add_usage(c.endpoint, c.usage)

    # Legacy rows from before CoachCall: only those older than the first CoachCall.
    first = await CoachCall.find({"user_id": current_user.id}).sort([("created_at", 1)]).first_or_none()
    legacy_cutoff = first.created_at if first else None
    legacy_q: dict = {"$gte": since}
    if legacy_cutoff:
        legacy_q["$lt"] = legacy_cutoff
    for m in await CoachMessage.find({"user_id": current_user.id, "role": "coach", "created_at": legacy_q}).to_list():
        add_usage("tip" if m.kind == "question" else m.kind, m.usage)
        add_outcome("said", m.usage)
    for r in await CoachReview.find({"user_id": current_user.id, "created_at": legacy_q}).to_list():
        add_usage("review", r.usage)
        add_outcome("said", r.usage)

    for acc in by_outcome.values():
        acc.cost_usd = round(acc.cost_usd, 6)
    cost = round(sum(a.cost_usd for a in by_outcome.values()), 6)
    return UsageResponse(days=days, total=total, by_kind=by_kind, by_outcome=by_outcome, cost_usd=cost)
