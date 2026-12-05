"""Measure the size of the AI-coach context on a realistic fixture.

Usage: uv run python scripts/measure_coach_context.py
Needs MongoDB on localhost:27017 (uses the throwaway DB `gymcoach_measure`).
Tokens are an estimate: len(json) / 3.5 (mixed ru/en JSON), no network.
"""

import asyncio
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from beanie import init_beanie  # noqa: E402
from pymongo import AsyncMongoClient  # noqa: E402

from app.auth.models import User  # noqa: E402
from app.coach import context, prompts  # noqa: E402
from app.coach.models import CoachCall, CoachMessage, CoachReview  # noqa: E402
from app.coach.routes import _dump  # noqa: E402
from app.exercises.models import Exercise  # noqa: E402
from app.programs.models import Program, ProgramExercise, ProgramSet  # noqa: E402
from app.workouts.models import Setting, Workout, WorkoutSet  # noqa: E402

NAMES = [
    ("Barbell Bench Press", "Chest", "Barbell"), ("Incline Dumbbell Press", "Chest", "Dumbbell"),
    ("Cable Fly", "Chest", "Cable"), ("Overhead Press", "Shoulders", "Barbell"),
    ("Lateral Raise", "Shoulders", "Dumbbell"), ("Triceps Pushdown", "Arms", "Cable"),
    ("Assisted Dip", "Chest", "Machine"), ("Skull Crusher", "Arms", "Barbell"),
]
GROUPS = [None, None, "A", "A", "B", "B", None, None]  # 2 supersets


def build_fixture_data(user_id: str, exercises: list[Exercise]):
    rnd = random.Random(7)
    now = datetime.now(timezone.utc)
    program = Program(
        user_id=user_id, name="Push day",
        exercises=[
            ProgramExercise(
                exercise_id=ex.id, exercise_name=ex.name, exercise_equipment=ex.equipment,
                superset_group=GROUPS[i], order=i + 1,
                sets=[ProgramSet(set_number=n, target_reps=10, target_weight_kg=40.0 + 5 * i) for n in range(1, 5)],
            )
            for i, ex in enumerate(exercises)
        ],
    )

    def session(days_ago: int, bump: float, finished=True):
        start = now - timedelta(days=days_ago, minutes=60)
        sets, t = [], start
        for i, ex in enumerate(exercises):
            for n in range(1, 5):
                t += timedelta(seconds=rnd.randint(60, 150))
                sets.append(WorkoutSet(
                    exercise_id=ex.id, exercise_name=ex.name, exercise_muscle_group=ex.muscle_group,
                    exercise_equipment=ex.equipment, superset_group=GROUPS[i], set_number=n,
                    weight_kg=40.0 + 5 * i + bump, reps=rnd.randint(8, 12), rpe=rnd.randint(6, 10), logged_at=t,
                ))
        return Workout(
            user_id=user_id, program_id=program.id, program_version=1, started_at=start,
            completed_at=(t + timedelta(minutes=2)) if finished else None, sets=sets,
        )

    past = [session(3 + 3 * k, -2.5 * k) for k in range(6)]
    current = session(0, 2.5, finished=False)
    return program, past, current


async def main() -> None:
    client = AsyncMongoClient("mongodb://localhost:27017")
    db = client["gymcoach_measure"]
    await client.drop_database("gymcoach_measure")
    await init_beanie(database=db, document_models=[User, Exercise, Program, Workout, Setting, CoachMessage, CoachReview, CoachCall])
    user_id = "measure-user"
    exercises = [Exercise(name=n, muscle_group=m, equipment=e, is_assisted=(n == "Assisted Dip"), name_ru=n) for n, m, e in NAMES]
    for ex in exercises:
        await ex.insert()
    program, past, current = build_fixture_data(user_id, exercises)
    await program.insert()
    for w in past:
        await w.insert()
    # active workout: about half of it logged
    full = current.sets
    current.sets = full[: len(full) // 2]
    await current.insert()
    await Setting(user_id=user_id, key="language", value="ru").insert()
    await CoachReview(user_id=user_id, workout_id=past[0].id, bullets=[], feel="ok").insert()
    await CoachMessage(user_id=user_id, workout_id=current.id, kind="tip", role="coach", text="Держи 60 кг, добавь повтор.").insert()

    last = current.sets[-1]
    tip_ctx = await context.build_tip_context(current, user_id, last.id, None, last.superset_group) if last.superset_group else await context.build_tip_context(current, user_id, last.id, last.exercise_id, None)
    pre_ctx = await context.build_pre_workout_context(program, past[0], user_id)  # before the active one is finished
    current.sets = full
    current.completed_at = datetime.now(timezone.utc)
    await current.save()
    review_ctx = await context.build_review_context(current, user_id)

    sys_chars = len(prompts.SYSTEM_PROMPT)
    print(f"system prompt: {sys_chars} chars (~{sys_chars / 3.5:.0f} tok, cached)")
    for name, ctx in (("tip", tip_ctx), ("review", review_ctx), ("pre_workout", pre_ctx)):
        n = len(_dump(ctx))
        print(f"{name}: {n} chars, ~{n / 3.5:.0f} tokens")
        if "-v" in sys.argv:
            print(_dump(ctx))
    await client.drop_database("gymcoach_measure")
    await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
