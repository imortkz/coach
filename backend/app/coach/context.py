"""Collect everything the coach model needs from the database as plain dicts."""

from datetime import datetime, timezone

from app.coach.models import CoachMessage, CoachReview
from app.exercises.models import Exercise
from app.programs.models import Program, ProgramExercise
from app.workouts.models import Setting, Workout, WorkoutSet
from app.workouts.routes import (
    EQUIPMENT_INCREMENTS,
    _compute_suggestions,
    _rest_seconds_map,
    compute_progression,
)

HISTORY_TIP = 3  # past sessions per focus exercise in a tip
HISTORY_REVIEW = 2  # per exercise in a review
HISTORY_PRE = 1  # per exercise before a workout (besides the last session itself)
RECENT_FEELS = 3


async def get_language(user_id: str) -> str:
    setting = await Setting.find_one({"user_id": user_id, "key": "language"})
    return setting.value if setting and setting.value in ("ru", "en") else "en"


async def _increment(exercise: Exercise | None, user_id: str) -> float | None:
    if exercise is None:
        return None
    key = f"progression_increment_{exercise.equipment.lower().replace(' ', '_')}"
    setting = await Setting.find_one({"user_id": user_id, "key": key})
    if setting:
        try:
            return float(setting.value)
        except ValueError:
            pass
    return EQUIPMENT_INCREMENTS.get(exercise.equipment)


def _fmt(weight: float | None, reps: int | None, rpe: int | None = None, warmup: bool = False) -> str:
    """One set as "60x12@8" (w-prefix = warmup, "-" = no weight, e.g. bodyweight)."""
    w = "-" if weight is None else f"{weight:g}"
    r = "?" if reps is None else str(reps)
    return f"{'w' if warmup else ''}{w}x{r}" + (f"@{rpe}" if rpe is not None else "")


def _set_str(s: WorkoutSet) -> str:
    return _fmt(s.weight_kg, s.reps, s.rpe, s.is_warmup)


def _rel_day(when: datetime | None) -> str:
    if when is None:
        return "?"
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    days = (datetime.now(timezone.utc).date() - when.date()).days
    return f"-{days}d"


class Refs:
    """Short aliases (e1, e2, ...) for exercises, so long ids and names appear once
    in the `exercises` reference map instead of in every set."""

    def __init__(self) -> None:
        self.alias: dict[str, str] = {}
        self.info: dict[str, dict] = {}

    def add(self, exercise_id: str) -> str:
        if exercise_id not in self.alias:
            self.alias[exercise_id] = f"e{len(self.alias) + 1}"
        return self.alias[exercise_id]

    def __getitem__(self, exercise_id: str) -> str:
        return self.add(exercise_id)

    def reference(self) -> dict[str, dict]:
        return {self.alias[eid]: info for eid, info in self.info.items() if eid in self.alias}


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None and v != [] and v != {} and v is not False}


def _sets_lines(sets: list[WorkoutSet], started_at: datetime, refs: Refs, only: set[str] | None = None) -> list[str]:
    """Chronological sets as "e1#2 60x8@7 r90" (exercise alias, set number, set, rest before in seconds)."""
    rest = _rest_seconds_map(sets)
    out = []
    for s in sorted(sets, key=lambda x: x.logged_at):
        if only is not None and s.exercise_id not in only:
            continue
        line = f"{refs[s.exercise_id]}#{s.set_number} {_set_str(s)}"
        if rest.get(s.id) is not None:
            line += f" r{rest[s.id]}"
        out.append(line)
    return out


def _plan_exercises(program: Program | None, version: int | None) -> list[ProgramExercise]:
    if program is None:
        return []
    if version is not None and version != program.current_version:
        snap = next((v for v in program.versions if v.version == version), None)
        if snap is not None:
            return snap.exercises
    return program.exercises


def _plan_list(exercises: list[ProgramExercise], refs: Refs) -> list[dict]:
    """Plan targets as strings ("60x8" per set, w-prefix = warmup), one row per exercise."""
    return [
        _clean({
            "ex": refs[pe.exercise_id],
            "targets": [
                _fmt(ps.target_weight_kg, ps.target_reps, None, ps.is_warmup)
                for ps in sorted(pe.sets, key=lambda s: s.set_number)
            ],
        })
        for pe in sorted(exercises, key=lambda e: e.order)
    ]


async def _history(exercise_id: str, user_id: str, exclude_workout_id: str | None, limit: int) -> list[str]:
    """Past sessions, newest first, each as "-3d: 60x12@8,60x12@9"."""
    query: dict = {
        "user_id": user_id,
        "completed_at": {"$ne": None},
        "sets.exercise_id": exercise_id,
    }
    if exclude_workout_id:
        query["_id"] = {"$ne": exclude_workout_id}
    workouts = await Workout.find(query).sort([("completed_at", -1)]).limit(limit).to_list()
    return [
        f"{_rel_day(w.completed_at)}: "
        + ",".join(
            _set_str(s) for s in sorted(w.sets, key=lambda x: x.set_number) if s.exercise_id == exercise_id
        )
        for w in workouts
    ]


async def _register(refs: Refs, exercise_id: str, user_id: str, names: dict[str, str], group: str | None = None) -> None:
    """Fill the reference entry for an exercise (name/equipment/assisted/increment once)."""
    refs.add(exercise_id)
    existing = refs.info.get(exercise_id)
    if existing is not None:
        if group and "superset_group" not in existing:
            existing["superset_group"] = group
        return
    exercise = await Exercise.get(exercise_id)
    refs.info[exercise_id] = _clean({
        "id": exercise_id,
        "name": exercise.name if exercise else names.get(exercise_id, ""),
        "equipment": exercise.equipment if exercise else None,
        "is_assisted": bool(exercise and exercise.is_assisted),
        "increment_kg": await _increment(exercise, user_id),
        "superset_group": group,
    })


def _suggestion(s) -> dict | None:
    return _clean(s.model_dump()) if s else None


async def _recent_feel(user_id: str) -> list[str]:
    reviews = (
        await CoachReview.find({"user_id": user_id, "feel": {"$ne": None}})
        .sort([("created_at", -1)])
        .limit(RECENT_FEELS)
        .to_list()
    )
    return [r.feel for r in reviews if r.feel]


async def _conversation(workout_id: str, user_id: str) -> list[dict]:
    messages = (
        await CoachMessage.find({"user_id": user_id, "workout_id": workout_id})
        .sort([("created_at", 1)])
        .to_list()
    )
    out = []
    for m in messages:
        item = {"role": m.role, "kind": m.kind, "text": m.text}
        if m.options:
            item["options"] = [o.label for o in m.options]
        if m.chosen_option is not None:
            item["chosen_option"] = m.chosen_option
        out.append(item)
    return out


async def _register_workout(refs: Refs, workout: Workout, program: Program | None, user_id: str) -> None:
    """Register plan exercises and everything logged so far (plan order first)."""
    names = {s.exercise_id: s.exercise_name for s in workout.sets}
    groups: dict[str, str | None] = {}
    plan = sorted(_plan_exercises(program, workout.program_version), key=lambda e: e.order)
    for pe in plan:
        names.setdefault(pe.exercise_id, pe.exercise_name)
        groups[pe.exercise_id] = pe.superset_group
    for s in workout.sets:
        groups.setdefault(s.exercise_id, s.superset_group)
    for eid in [pe.exercise_id for pe in plan] + [s.exercise_id for s in workout.sets]:
        await _register(refs, eid, user_id, names, groups.get(eid))


async def _base(workout: Workout, user_id: str, refs: Refs | None = None) -> dict:
    """Shared context: everything but the per-exercise focus/history. Sets are NOT
    included here (callers decide how much of the workout the model needs)."""
    refs = refs or Refs()
    program = await Program.get(workout.program_id) if workout.program_id else None
    await _register_workout(refs, workout, program, user_id)
    ctx = _clean({
        "language": await get_language(user_id),
        "program": f"{program.name} v{workout.program_version}" if program and workout.program_version else (program.name if program else None),
        "plan": _plan_list(_plan_exercises(program, workout.program_version), refs),
        "coach_messages_this_workout": await _conversation(workout.id, user_id),
        "recent_feel": await _recent_feel(user_id),
    })
    # keep the mandatory keys present even when empty
    ctx.setdefault("coach_messages_this_workout", [])
    ctx.setdefault("recent_feel", [])
    ctx["_refs"] = refs
    return ctx


def _finish(ctx: dict, refs: Refs) -> dict:
    ctx.pop("_refs", None)
    out = {"exercises": refs.reference()}
    out.update(ctx)
    return out


async def _reply_context(workout: Workout, user_id: str) -> dict:
    """Context for answering a free-text owner reply: the whole workout so far."""
    ctx = await _base(workout, user_id)
    refs = ctx["_refs"]
    ctx["workout_sets_so_far"] = _sets_lines(workout.sets, workout.started_at, refs)
    return _finish(ctx, refs)


def focus_exercise_ids(workout: Workout, program: Program | None, exercise_id: str | None, superset_group: str | None) -> list[str]:
    if exercise_id and not superset_group:
        return [exercise_id]
    ids: list[str] = []
    for pe in _plan_exercises(program, workout.program_version):
        if pe.superset_group == superset_group and pe.exercise_id not in ids:
            ids.append(pe.exercise_id)
    for s in workout.sets:
        if s.superset_group == superset_group and s.exercise_id not in ids:
            ids.append(s.exercise_id)
    if exercise_id and exercise_id not in ids:
        ids.append(exercise_id)
    return ids


def _next_set(workout: Workout, program: Program | None, focus_ids: list[str]) -> tuple[str, int] | None:
    """The set the owner does next within the focus (a superset alternates: the member with
    the fewest logged sets goes next, plan order breaks ties). None once the plan is done."""
    plan = {pe.exercise_id: pe for pe in _plan_exercises(program, workout.program_version)}
    done = {eid: sum(1 for s in workout.sets if s.exercise_id == eid) for eid in focus_ids}
    open_ids = [eid for eid in focus_ids if eid not in plan or done[eid] < len(plan[eid].sets)]
    if not open_ids:
        return None
    eid = min(open_ids, key=lambda e: (done[e], focus_ids.index(e)))
    return eid, done[eid] + 1


async def build_tip_context(workout: Workout, user_id: str, last_set_id: str, exercise_id: str | None, superset_group: str | None) -> dict:
    refs = Refs()
    ctx = await _base(workout, user_id, refs)
    program = await Program.get(workout.program_id) if workout.program_id else None
    names = {s.exercise_id: s.exercise_name for s in workout.sets}
    focus_ids = focus_exercise_ids(workout, program, exercise_id, superset_group)
    focus = []
    for eid in focus_ids:
        await _register(refs, eid, user_id, names, superset_group)
        suggestion = (
            await compute_progression(eid, workout.program_id, user_id) if workout.program_id else None
        )
        focus.append(_clean({
            "ex": refs[eid],
            "rule_based_suggestion": _suggestion(suggestion),
            "history_last_sessions": await _history(eid, user_id, workout.id, HISTORY_TIP),
        }))
    focus_set = set(focus_ids)
    ctx["focus"] = _clean({"superset_group": superset_group, "exercises": focus})
    # Full sets only for the exercises in focus; the rest done so far is a one-line digest.
    ctx["workout_sets_so_far"] = _sets_lines(workout.sets, workout.started_at, refs, only=focus_set)
    other: dict[str, str] = {}
    for s in sorted(workout.sets, key=lambda x: x.logged_at):
        if s.exercise_id in focus_set:
            continue
        work = [x for x in workout.sets if x.exercise_id == s.exercise_id and not x.is_warmup]
        top = max(work, key=lambda x: (x.weight_kg or 0, x.reps or 0), default=None)
        other[refs[s.exercise_id]] = f"{len(work)} sets, top {_set_str(top)}" if top else "warmup only"
    if other:
        ctx["other_done"] = other
    ctx["tips_used"] = sum(
        1 for m in ctx["coach_messages_this_workout"] if m["role"] == "coach" and m["kind"] != "ack"
    )
    nxt = _next_set(workout, program, focus_ids)
    if nxt:
        ctx["next_set"] = {"ex": refs[nxt[0]], "set": nxt[1]}
    return _finish(ctx, refs)


async def build_review_context(workout: Workout, user_id: str) -> dict:
    refs = Refs()
    ctx = await _base(workout, user_id, refs)
    names = {s.exercise_id: s.exercise_name for s in workout.sets}
    ctx["workout_sets"] = _sets_lines(workout.sets, workout.started_at, refs)
    history = {}
    for eid in dict.fromkeys(s.exercise_id for s in workout.sets):
        await _register(refs, eid, user_id, names)
        past = await _history(eid, user_id, workout.id, HISTORY_REVIEW)
        if past:
            history[refs[eid]] = past
    ctx["history_previous_sessions"] = history
    # After completion compute_progression sees THIS workout as the latest one,
    # so its output is the rule-based suggestion for next time.
    if workout.program_id:
        suggestions = await _compute_suggestions(workout.program_id, user_id)
        ctx["rule_based_next_time"] = {refs[eid]: _suggestion(s) for eid, s in suggestions.items()}
    if workout.completed_at:
        ctx["duration_min"] = round((workout.completed_at - workout.started_at).total_seconds() / 60)
    return _finish(ctx, refs)


async def build_pre_workout_context(program: Program, last_workout: Workout, user_id: str) -> dict:
    refs = Refs()
    names = {s.exercise_id: s.exercise_name for s in last_workout.sets}
    groups = {pe.exercise_id: pe.superset_group for pe in program.exercises}
    for pe in program.exercises:
        names.setdefault(pe.exercise_id, pe.exercise_name)
    plan_ids = [pe.exercise_id for pe in sorted(program.exercises, key=lambda e: e.order)]
    for eid in plan_ids + [s.exercise_id for s in last_workout.sets]:
        await _register(refs, eid, user_id, names, groups.get(eid))
    history = {}
    for eid in dict.fromkeys(s.exercise_id for s in last_workout.sets):
        # the last session itself is in last_session_sets; add one session before it
        past = await _history(eid, user_id, last_workout.id, HISTORY_PRE)
        if past:
            history[refs[eid]] = past
    suggestions = await _compute_suggestions(program.id, user_id)
    ctx = _clean({
        "language": await get_language(user_id),
        "program": f"{program.name} v{program.current_version}",
        "plan": _plan_list(program.exercises, refs),
        "last_session": _rel_day(last_workout.completed_at),
        "last_session_sets": _sets_lines(last_workout.sets, last_workout.started_at, refs),
        "history_previous_sessions": history,
        "rule_based_next_time": {refs[eid]: _suggestion(s) for eid, s in suggestions.items()},
        "recent_feel": await _recent_feel(user_id),
    })
    ctx.setdefault("recent_feel", [])
    return _finish(ctx, refs)
