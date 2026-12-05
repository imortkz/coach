"""Collect everything the coach model needs from the database as plain dicts."""

from datetime import datetime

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

HISTORY_SESSIONS = 5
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


def _set_dict(s: WorkoutSet, started_at: datetime, rest: int | None) -> dict:
    return {
        "set_id": s.id,
        "exercise_id": s.exercise_id,
        "exercise": s.exercise_name,
        "superset_group": s.superset_group,
        "set_number": s.set_number,
        "weight_kg": s.weight_kg,
        "reps": s.reps,
        "rpe": s.rpe,
        "warmup": s.is_warmup,
        "rest_before_s": rest,
        "at_min": round((s.logged_at - started_at).total_seconds() / 60, 1),
    }


def _workout_sets(workout: Workout) -> list[dict]:
    rest = _rest_seconds_map(workout.sets)
    ordered = sorted(workout.sets, key=lambda s: s.logged_at)
    return [_set_dict(s, workout.started_at, rest.get(s.id)) for s in ordered]


def _plan_exercises(program: Program | None, version: int | None) -> list[ProgramExercise]:
    if program is None:
        return []
    if version is not None and version != program.current_version:
        snap = next((v for v in program.versions if v.version == version), None)
        if snap is not None:
            return snap.exercises
    return program.exercises


def _plan_dict(exercises: list[ProgramExercise]) -> list[dict]:
    return [
        {
            "exercise_id": pe.exercise_id,
            "exercise": pe.exercise_name,
            "superset_group": pe.superset_group,
            "targets": [
                {
                    "set_number": ps.set_number,
                    "reps": ps.target_reps,
                    "weight_kg": ps.target_weight_kg,
                    "warmup": ps.is_warmup,
                }
                for ps in sorted(pe.sets, key=lambda s: s.set_number)
            ],
        }
        for pe in sorted(exercises, key=lambda e: e.order)
    ]


async def _history(exercise_id: str, user_id: str, exclude_workout_id: str | None) -> list[dict]:
    query: dict = {
        "user_id": user_id,
        "completed_at": {"$ne": None},
        "sets.exercise_id": exercise_id,
    }
    if exclude_workout_id:
        query["_id"] = {"$ne": exclude_workout_id}
    workouts = await Workout.find(query).sort([("completed_at", -1)]).limit(HISTORY_SESSIONS).to_list()
    return [
        {
            "date": w.completed_at.date().isoformat() if w.completed_at else None,
            "sets": [
                {"weight_kg": s.weight_kg, "reps": s.reps, "rpe": s.rpe, "warmup": s.is_warmup}
                for s in sorted(w.sets, key=lambda x: x.set_number)
                if s.exercise_id == exercise_id
            ],
        }
        for w in workouts
    ]


async def _exercise_info(exercise_id: str, user_id: str, exercise_names: dict[str, str]) -> dict:
    exercise = await Exercise.get(exercise_id)
    return {
        "exercise_id": exercise_id,
        "name": exercise.name if exercise else exercise_names.get(exercise_id, ""),
        "equipment": exercise.equipment if exercise else "",
        "is_assisted": bool(exercise and exercise.is_assisted),
        "increment_kg": await _increment(exercise, user_id),
    }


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


async def _base(workout: Workout, user_id: str) -> dict:
    program = await Program.get(workout.program_id) if workout.program_id else None
    return {
        "language": await get_language(user_id),
        "program": {"name": program.name, "version": workout.program_version} if program else None,
        "plan": _plan_dict(_plan_exercises(program, workout.program_version)),
        "workout_sets_so_far": _workout_sets(workout),
        "coach_messages_this_workout": await _conversation(workout.id, user_id),
        "recent_feel": await _recent_feel(user_id),
    }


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


async def build_tip_context(workout: Workout, user_id: str, last_set_id: str, exercise_id: str | None, superset_group: str | None) -> dict:
    ctx = await _base(workout, user_id)
    program = await Program.get(workout.program_id) if workout.program_id else None
    names = {s.exercise_id: s.exercise_name for s in workout.sets}
    focus_ids = focus_exercise_ids(workout, program, exercise_id, superset_group)
    focus = []
    for eid in focus_ids:
        info = await _exercise_info(eid, user_id, names)
        suggestion = (
            await compute_progression(eid, workout.program_id, user_id) if workout.program_id else None
        )
        info["rule_based_suggestion"] = suggestion.model_dump() if suggestion else None
        info["history_last_sessions"] = await _history(eid, user_id, workout.id)
        focus.append(info)
    ctx["focus"] = {"superset_group": superset_group, "exercises": focus}
    ctx["last_set_id"] = last_set_id
    ctx["tips_used"] = sum(1 for m in ctx["coach_messages_this_workout"] if m["role"] == "coach")
    return ctx


async def build_review_context(workout: Workout, user_id: str) -> dict:
    ctx = await _base(workout, user_id)
    names = {s.exercise_id: s.exercise_name for s in workout.sets}
    exercises = []
    for eid in dict.fromkeys(s.exercise_id for s in workout.sets):
        info = await _exercise_info(eid, user_id, names)
        info["history_previous_sessions"] = await _history(eid, user_id, workout.id)
        exercises.append(info)
    ctx["exercises"] = exercises
    # After completion compute_progression sees THIS workout as the latest one,
    # so its output is the rule-based suggestion for next time.
    if workout.program_id:
        ctx["rule_based_next_time"] = {
            eid: s.model_dump() for eid, s in (await _compute_suggestions(workout.program_id, user_id)).items()
        }
    if workout.completed_at:
        ctx["duration_min"] = round((workout.completed_at - workout.started_at).total_seconds() / 60)
    return ctx


async def build_pre_workout_context(program: Program, last_workout: Workout, user_id: str) -> dict:
    names = {s.exercise_id: s.exercise_name for s in last_workout.sets}
    exercises = []
    for eid in dict.fromkeys(s.exercise_id for s in last_workout.sets):
        info = await _exercise_info(eid, user_id, names)
        info["history_last_sessions"] = await _history(eid, user_id, None)
        exercises.append(info)
    return {
        "language": await get_language(user_id),
        "program": {"name": program.name, "version": program.current_version},
        "plan": _plan_dict(program.exercises),
        "last_session_sets": _workout_sets(last_workout),
        "exercises": exercises,
        "rule_based_next_time": {
            eid: s.model_dump() for eid, s in (await _compute_suggestions(program.id, user_id)).items()
        },
        "recent_feel": await _recent_feel(user_id),
    }
