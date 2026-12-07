"""Coach tests — the Anthropic client is always mocked, no network."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app import config
from app.coach import llm
from app.coach.models import CoachCall, CoachMessage, CoachReview, Usage
from app.config import DEV_USER_ID
from app.exercises.models import Exercise
from app.programs.models import Program, ProgramExercise, ProgramSet
from app.workouts.models import Setting, Workout, WorkoutSet

USAGE = Usage(input_tokens=1200, output_tokens=60, cache_read=900)


class FakeLLM:
    """Replaces llm.generate; records prompts and returns queued results."""

    def __init__(self):
        self.calls: list[dict] = []
        self.queue: list = []

    def push(self, data, usage=USAGE):
        """data=None queues a failed call (API error/timeout)."""
        if data is None:
            self.queue.append(llm.LLMResult(data=None, usage=Usage(), error_type="TimeoutError", duration_ms=5))
        else:
            self.queue.append(llm.LLMResult(data=data, usage=usage, duration_ms=5))

    async def __call__(self, system, user_text, tool, max_tokens=600):
        self.calls.append({"system": system, "ctx": json.loads(user_text), "tool": tool["name"], "max_tokens": max_tokens})
        if self.queue:
            return self.queue.pop(0)
        return llm.LLMResult(data=None, usage=Usage(), error_type="TimeoutError")


@pytest.fixture
def fake_llm(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
    fake = FakeLLM()
    monkeypatch.setattr(llm, "generate", fake)
    return fake


@pytest_asyncio.fixture
async def bench(db):
    ex = Exercise(name="Bench Press", muscle_group="Chest", equipment="Barbell")
    await ex.insert()
    return ex


@pytest_asyncio.fixture
async def assisted(db):
    ex = Exercise(name="Assisted Pull-up", muscle_group="Back", equipment="Machine", is_assisted=True)
    await ex.insert()
    return ex


@pytest_asyncio.fixture
async def curl(db):
    ex = Exercise(name="Curl", muscle_group="Arms", equipment="Dumbbell")
    await ex.insert()
    return ex


def _pe(ex, order, group=None):
    return ProgramExercise(
        exercise_id=ex.id,
        exercise_name=ex.name,
        exercise_equipment=ex.equipment,
        superset_group=group,
        order=order,
        sets=[ProgramSet(set_number=1, target_reps=8, target_weight_kg=60.0)],
    )


def _ws(ex, n, weight, reps, rpe=None, group=None, at=None):
    return WorkoutSet(
        exercise_id=ex.id,
        exercise_name=ex.name,
        exercise_equipment=ex.equipment,
        superset_group=group,
        set_number=n,
        weight_kg=weight,
        reps=reps,
        rpe=rpe,
        logged_at=at or datetime.now(timezone.utc),
    )


@pytest_asyncio.fixture
async def program(test_user, bench, curl):
    p = Program(user_id=test_user.id, name="Push", exercises=[_pe(bench, 1), _pe(curl, 2, "A")])
    await p.insert()
    return p


@pytest_asyncio.fixture
async def workout(test_user, program, bench):
    """Active workout with two bench sets logged."""
    now = datetime.now(timezone.utc)
    w = Workout(
        user_id=test_user.id,
        program_id=program.id,
        program_version=program.current_version,
        started_at=now - timedelta(minutes=10),
        sets=[
            _ws(bench, 1, 60.0, 8, rpe=7, at=now - timedelta(minutes=6)),
            _ws(bench, 2, 60.0, 6, rpe=10, at=now - timedelta(minutes=2)),
        ],
    )
    await w.insert()
    return w


def tip_req(w, ex):
    return {"exercise_id": ex.id, "last_set_id": w.sets[-1].id}


SAY = {"silent": False, "kind": "tip", "text": "Reps dropped, keep 60 kg."}


class TestStatusAndDisabled:
    async def test_status_disabled_without_key(self, client, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
        assert (await client.get("/api/coach/status")).json() == {"enabled": False}

    async def test_status_enabled_with_key(self, client, fake_llm):
        assert (await client.get("/api/coach/status")).json() == {"enabled": True}

    async def test_everything_204_without_key(self, client, workout, bench, program, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204
        assert (await client.get(f"/api/coach/pre-workout?program_id={program.id}")).status_code == 204
        workout.completed_at = datetime.now(timezone.utc)
        await workout.save()
        assert (await client.post(f"/api/coach/workouts/{workout.id}/review")).status_code == 204
        assert await CoachMessage.find_all().count() == 0

    async def test_workout_api_untouched_without_key(self, client, program, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
        assert (await client.post("/api/workouts", json={"program_id": program.id})).status_code == 201


class TestTip:
    async def test_tip_saved_and_returned(self, client, fake_llm, workout, bench):
        fake_llm.push(SAY)
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 200
        body = r.json()
        assert body["text"] == SAY["text"] and body["kind"] == "tip" and body["options"] == []
        saved = await CoachMessage.get(body["id"])
        assert saved.usage.cache_read == 900 and saved.last_set_id == workout.sets[-1].id

    async def test_silent_is_204_and_not_saved(self, client, fake_llm, workout, bench):
        fake_llm.push({"silent": True})
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204
        assert await CoachMessage.find_all().count() == 0

    async def test_same_set_is_idempotent(self, client, fake_llm, workout, bench):
        fake_llm.push(SAY)
        a = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        b = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert a.json()["id"] == b.json()["id"] and len(fake_llm.calls) == 1

    async def test_limit_per_workout(self, client, fake_llm, workout, bench, monkeypatch):
        monkeypatch.setattr(config, "COACH_MAX_TIPS_PER_WORKOUT", 2)
        for i in range(3):
            workout.sets.append(_ws(bench, 3 + i, 60.0, 6))
            await workout.save()
            fake_llm.push({**SAY, "text": f"tip {i}"})
        codes = []
        for _ in range(3):
            r = await client.post(
                f"/api/coach/workouts/{workout.id}/tip",
                json={"exercise_id": bench.id, "last_set_id": workout.sets[len(codes) + 2].id},
            )
            codes.append(r.status_code)
        assert codes == [200, 200, 204]
        assert len(fake_llm.calls) == 2  # no model call once the limit is hit

    async def test_ack_is_saved_quietly_and_does_not_use_the_limit(self, client, fake_llm, workout, bench, monkeypatch):
        monkeypatch.setattr(config, "COACH_MAX_TIPS_PER_WORKOUT", 1)
        for i in range(3):
            workout.sets.append(_ws(bench, 3 + i, 60.0, 8))
        await workout.save()
        fake_llm.push({"silent": False, "kind": "ack", "text": "RPE 7 fits the plan, keep 60.",
                       "options": [{"label": "x", "action": {"type": "prefill", "exercise_id": bench.id, "weight_kg": 60.0}}]})
        fake_llm.push({"silent": False, "kind": "ack", "text": "Same weight next set."})
        fake_llm.push({**SAY, "text": "Drop to 57.5."})
        bodies = []
        for i in range(3):
            r = await client.post(f"/api/coach/workouts/{workout.id}/tip",
                                  json={"exercise_id": bench.id, "last_set_id": workout.sets[2 + i].id})
            bodies.append(r.json())
        assert [b["kind"] for b in bodies] == ["ack", "ack", "tip"]  # two acks did not exhaust a limit of 1
        assert bodies[0]["options"] == []
        assert fake_llm.calls[2]["ctx"]["tips_used"] == 0
        assert [m["kind"] for m in fake_llm.calls[2]["ctx"]["coach_messages_this_workout"]] == ["ack", "ack"]
        outcomes = [c.outcome for c in await CoachCall.find_all().to_list()]
        assert outcomes.count("ack") == 2 and outcomes.count("said") == 1

    def test_leaked_tail_is_cut(self):
        from app.coach.routes import _clean_text
        assert _clean_text("Возьми 6 кг и посмотри, как пойдёт.moved") == "Возьми 6 кг и посмотри, как пойдёт."
        assert _clean_text("Начни с 15 кг, а не с 17.5.}") == "Начни с 15 кг, а не с 17.5."
        assert _clean_text("Keep 60 kg. Next set same.") == "Keep 60 kg. Next set same."  # English text untouched
        assert _clean_text("Держи 40 кг на RPE 8") == "Держи 40 кг на RPE 8"

    async def test_api_error_is_204_and_workout_intact(self, client, fake_llm, workout, bench):
        fake_llm.push(None)  # generate() reports any API failure/timeout as data=None
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204
        assert len((await Workout.get(workout.id)).sets) == 2

    async def test_question_needs_two_options_and_actions_are_sanitized(self, client, fake_llm, workout, bench):
        fake_llm.push({
            "silent": False, "kind": "question", "text": "How did that feel?",
            "options": [
                {"label": "Heavy", "action": {"type": "prefill", "exercise_id": bench.id, "weight_kg": 57.5, "reps": 6}},
                {"label": "Fine", "action": {"type": "prefill", "exercise_id": bench.id, "weight_kg": 200.0}},
            ],
        })
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        body = r.json()
        assert body["kind"] == "question"
        assert body["options"][0]["action"] == {"type": "prefill", "exercise_id": bench.id, "weight_kg": 57.5, "reps": 6}
        assert body["options"][1]["action"] is None  # absurd weight dropped, label kept

    async def test_prefill_for_plan_exercise_not_started_yet(self, client, fake_llm, workout, bench, curl, test_user):
        """The next exercise has no logged set: its anchor comes from history (else the plan target)."""
        past = Workout(user_id=test_user.id, program_id=workout.program_id, started_at=datetime.now(timezone.utc) - timedelta(days=3),
                       completed_at=datetime.now(timezone.utc) - timedelta(days=3), sets=[_ws(curl, 1, 12.0, 10)])
        await past.insert()
        fake_llm.push({
            "silent": False, "kind": "question", "text": "Curls next?",
            "options": [
                {"label": "Same", "action": {"type": "prefill", "exercise_id": curl.id, "weight_kg": 12.0, "reps": 10}},
                {"label": "Way more", "action": {"type": "prefill", "exercise_id": curl.id, "weight_kg": 40.0}},
            ],
        })
        body = (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).json()
        assert body["options"][0]["action"] == {"type": "prefill", "exercise_id": curl.id, "weight_kg": 12.0, "reps": 10}
        assert body["options"][1]["action"] is None  # 40 kg is far from the 12 kg anchor

    async def test_prefill_anchor_falls_back_to_plan_target(self, client, fake_llm, workout, bench, curl):
        fake_llm.push({
            "silent": False, "kind": "question", "text": "Curls next?",
            "options": [
                {"label": "Plan", "action": {"type": "prefill", "exercise_id": curl.id, "weight_kg": 60.0, "reps": 8}},
                {"label": "Skip"},
            ],
        })
        body = (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).json()
        assert body["options"][0]["action"]["weight_kg"] == 60.0

    async def test_question_with_one_option_degrades_to_tip(self, client, fake_llm, workout, bench):
        fake_llm.push({"silent": False, "kind": "question", "text": "Ok?", "options": [{"label": "Yes"}]})
        body = (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).json()
        assert body["kind"] == "tip" and body["options"] == []

    async def test_unknown_set_404_and_finished_workout_204(self, client, fake_llm, workout, bench):
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json={"exercise_id": bench.id, "last_set_id": "nope"})
        assert r.status_code == 404
        workout.completed_at = datetime.now(timezone.utc)
        await workout.save()
        assert (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).status_code == 204

    async def test_target_required(self, client, fake_llm, workout):
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json={"last_set_id": "x"})
        assert r.status_code == 422


class TestIsolation:
    async def test_other_users_workout_is_404(self, client, fake_llm, bench):
        others = Workout(user_id="someone-else", sets=[_ws(bench, 1, 50.0, 8)])
        await others.insert()
        assert (await client.post(f"/api/coach/workouts/{others.id}/tip", json=tip_req(others, bench))).status_code == 404
        assert (await client.get(f"/api/coach/workouts/{others.id}/messages")).status_code == 404
        assert (await client.get(f"/api/coach/workouts/{others.id}/review")).status_code == 404
        assert (await client.post(f"/api/coach/workouts/{others.id}/review")).status_code == 404
        assert (await client.put(f"/api/coach/workouts/{others.id}/review/feel", json={"feel": "ok"})).status_code == 404

    async def test_other_users_message_and_program(self, client, fake_llm, db):
        m = CoachMessage(user_id="someone-else", workout_id="w", kind="tip", role="coach", text="hi")
        await m.insert()
        assert (await client.post(f"/api/coach/messages/{m.id}/reply", json={"text": "x"})).status_code == 404
        p = Program(user_id="someone-else", name="X", exercises=[])
        await p.insert()
        assert (await client.get(f"/api/coach/pre-workout?program_id={p.id}")).status_code == 404

    async def test_usage_counts_only_own(self, client, fake_llm, db):
        await CoachMessage(user_id="someone-else", kind="tip", role="coach", text="x", usage=USAGE).insert()
        await CoachMessage(user_id=DEV_USER_ID, kind="tip", role="coach", text="x", usage=USAGE).insert()
        total = (await client.get("/api/coach/usage")).json()["total"]
        assert total["calls"] == 1 and total["input_tokens"] == 1200


class TestContext:
    async def test_prompt_has_suggestion_history_language_feel_and_owner_answers(
        self, client, fake_llm, test_user, program, bench, workout
    ):
        # earlier completed session -> rule-based suggestion (all sets hit 8 reps -> +2.5 kg)
        past = Workout(
            user_id=test_user.id, program_id=program.id, program_version=1,
            started_at=datetime.now(timezone.utc) - timedelta(days=3),
            completed_at=datetime.now(timezone.utc) - timedelta(days=3),
            sets=[_ws(bench, 1, 60.0, 8, rpe=8), _ws(bench, 2, 60.0, 8, rpe=8)],
        )
        await past.insert()
        await Setting(user_id=test_user.id, key="language", value="ru").insert()
        await CoachReview(user_id=test_user.id, workout_id=past.id, bullets=[], feel="drained").insert()
        asked = CoachMessage(user_id=test_user.id, workout_id=workout.id, kind="question", role="coach",
                             text="Heavy?", options=[], created_at=datetime.now(timezone.utc) - timedelta(minutes=5))
        await asked.insert()
        await CoachMessage(user_id=test_user.id, workout_id=workout.id, kind="reply", role="user",
                           text="left shoulder twinges").insert()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))

        call = fake_llm.calls[0]
        ctx = call["ctx"]
        assert ctx["language"] == "ru"
        assert ctx["recent_feel"] == ["drained"]
        focus = ctx["focus"]["exercises"][0]
        info = ctx["exercises"][focus["ex"]]
        assert focus["rule_based_suggestion"]["type"] == "weight"
        assert focus["rule_based_suggestion"]["suggested_weight_kg"] == 62.5
        assert info["increment_kg"] == 2.5 and "is_assisted" not in info and info["id"] == bench.id
        assert focus["history_last_sessions"] == ["-3d: 60x8@8,60x8@8"]  # past session only, not the active one
        assert ctx["workout_sets_so_far"][0].startswith(f"{focus['ex']}#1 60x8@7")
        assert ctx["workout_sets_so_far"][1].startswith(f"{focus['ex']}#2 60x6@10")
        assert any("shoulder" in m["text"] for m in ctx["coach_messages_this_workout"])
        assert ctx["exercises"][ctx["plan"][0]["ex"]]["name"] == "Bench Press"
        assert "NEXT SET" in call["system"] and 'kind "ack"' in call["system"]

    async def test_assisted_exercise_flag(self, client, fake_llm, test_user, assisted):
        p = Program(user_id=test_user.id, name="Pull", exercises=[_pe(assisted, 1)])
        await p.insert()
        w = Workout(user_id=test_user.id, program_id=p.id, program_version=1, sets=[_ws(assisted, 1, 40.0, 8)])
        await w.insert()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{w.id}/tip", json=tip_req(w, assisted))
        ctx = fake_llm.calls[0]["ctx"]
        info = ctx["exercises"][ctx["focus"]["exercises"][0]["ex"]]
        assert info["is_assisted"] is True and info["increment_kg"] == 2.5

    async def test_superset_collects_all_members(self, client, fake_llm, test_user, bench, curl):
        p = Program(user_id=test_user.id, name="Arms", exercises=[_pe(bench, 1, "A"), _pe(curl, 2, "A")])
        await p.insert()
        now = datetime.now(timezone.utc)
        w = Workout(user_id=test_user.id, program_id=p.id, program_version=1, sets=[
            _ws(bench, 1, 60.0, 8, group="A", at=now - timedelta(minutes=3)),
            _ws(curl, 1, 14.0, 10, group="A", at=now - timedelta(minutes=2)),
        ])
        await w.insert()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{w.id}/tip", json={"superset_group": "A", "last_set_id": w.sets[-1].id})
        focus = fake_llm.calls[0]["ctx"]["focus"]
        assert focus["superset_group"] == "A"
        refs = fake_llm.calls[0]["ctx"]["exercises"]
        assert {refs[e["ex"]]["id"] for e in focus["exercises"]} == {bench.id, curl.id}
        assert [refs[e["ex"]]["increment_kg"] for e in focus["exercises"] if refs[e["ex"]]["id"] == curl.id] == [2.0]
        assert all(refs[e["ex"]]["superset_group"] == "A" for e in focus["exercises"])

    async def test_next_set_alternates_within_a_superset(self, client, fake_llm, test_user, bench, curl):
        three = [ProgramSet(set_number=n, target_reps=8) for n in (1, 2, 3)]
        p = Program(user_id=test_user.id, name="Arms", exercises=[
            ProgramExercise(exercise_id=bench.id, exercise_name=bench.name, superset_group="A", order=1, sets=three),
            ProgramExercise(exercise_id=curl.id, exercise_name=curl.name, superset_group="A", order=2, sets=three),
        ])
        await p.insert()
        now = datetime.now(timezone.utc)
        w = Workout(user_id=test_user.id, program_id=p.id, program_version=1, sets=[
            _ws(bench, 1, 60.0, 8, group="A", at=now - timedelta(minutes=5)),
            _ws(curl, 1, 14.0, 10, group="A", at=now - timedelta(minutes=4)),
            _ws(bench, 2, 60.0, 8, group="A", at=now - timedelta(minutes=2)),
        ])
        await w.insert()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{w.id}/tip", json={"superset_group": "A", "last_set_id": w.sets[-1].id})
        ctx = fake_llm.calls[0]["ctx"]
        assert ctx["exercises"][ctx["next_set"]["ex"]]["id"] == curl.id and ctx["next_set"]["set"] == 2
        # round complete -> the first member opens the next round
        w.sets.append(_ws(curl, 2, 14.0, 10, group="A"))
        await w.save()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{w.id}/tip", json={"superset_group": "A", "last_set_id": w.sets[-1].id})
        ctx = fake_llm.calls[1]["ctx"]
        assert ctx["exercises"][ctx["next_set"]["ex"]]["id"] == bench.id and ctx["next_set"]["set"] == 3

    async def test_old_program_version_plan_is_used(self, client, fake_llm, test_user, bench, workout, program):
        from app.programs.models import ProgramVersion
        old = ProgramVersion(version=1, name="Push v1", exercises=[_pe(bench, 1)])
        program.versions = [old]
        program.current_version = 2
        program.exercises = []
        await program.save()
        workout.program_version = 1
        await workout.save()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        ctx = fake_llm.calls[0]["ctx"]
        assert ctx["exercises"][ctx["plan"][0]["ex"]]["name"] == "Bench Press"


class TestReply:
    async def _question(self, client, fake_llm, workout, bench):
        fake_llm.push({
            "silent": False, "kind": "question", "text": "Too heavy?",
            "options": [{"label": "Yes", "action": {"type": "prefill", "exercise_id": bench.id, "weight_kg": 57.5}},
                        {"label": "No"}],
        })
        return (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).json()

    async def test_option_reply(self, client, fake_llm, workout, bench):
        q = await self._question(client, fake_llm, workout, bench)
        r = await client.post(f"/api/coach/messages/{q['id']}/reply", json={"option_index": 0})
        assert r.status_code == 200
        assert r.json()["reply"]["text"] == "Yes" and r.json()["coach_reply"] is None
        assert (await CoachMessage.get(q["id"])).chosen_option == 0
        assert len(fake_llm.calls) == 1  # option replies cost no model call
        again = await client.post(f"/api/coach/messages/{q['id']}/reply", json={"option_index": 1})
        assert again.status_code == 409
        out_of_range = await client.post(f"/api/coach/messages/{q['id']}/reply", json={"option_index": 5})
        assert out_of_range.status_code in (409, 422)

    async def test_text_reply_gets_short_coach_answer(self, client, fake_llm, workout, bench):
        q = await self._question(client, fake_llm, workout, bench)
        fake_llm.push({"silent": False, "kind": "tip", "text": "Then drop to 57.5 and stop if it hurts."})
        r = await client.post(f"/api/coach/messages/{q['id']}/reply", json={"text": "shoulder hurts"})
        body = r.json()
        assert body["reply"]["role"] == "user" and body["reply"]["text"] == "shoulder hurts"
        assert body["coach_reply"]["kind"] == "reply" and body["coach_reply"]["role"] == "coach"
        assert fake_llm.calls[1]["ctx"]["owner_reply"] == "shoulder hurts"
        assert "REPLY TO THE OWNER" in fake_llm.calls[1]["system"]
        msgs = (await client.get(f"/api/coach/workouts/{workout.id}/messages")).json()
        assert [m["role"] for m in msgs] == ["coach", "user", "coach"]

    async def test_text_reply_keeps_only_actionable_prefill(self, client, fake_llm, workout, bench):
        q = await self._question(client, fake_llm, workout, bench)
        fake_llm.push({"silent": False, "kind": "tip", "text": "Then 62.5 next set.", "options": [
            {"label": "62.5 x 8", "action": {"type": "prefill", "exercise_id": bench.id, "weight_kg": 62.5, "reps": 8}},
            {"label": "no action"},
        ]})
        body = (await client.post(f"/api/coach/messages/{q['id']}/reply", json={"text": "easy"})).json()
        reply = body["coach_reply"]
        assert reply["kind"] == "reply"
        assert reply["options"] == [{"label": "62.5 x 8", "action": {"type": "prefill", "exercise_id": bench.id, "weight_kg": 62.5, "reps": 8}}]

    async def test_text_reply_silent_coach(self, client, fake_llm, workout, bench):
        q = await self._question(client, fake_llm, workout, bench)
        fake_llm.push({"silent": True})
        body = (await client.post(f"/api/coach/messages/{q['id']}/reply", json={"text": "ok"})).json()
        assert body["coach_reply"] is None

    async def test_reply_validation(self, client, fake_llm, workout, bench):
        q = await self._question(client, fake_llm, workout, bench)
        assert (await client.post(f"/api/coach/messages/{q['id']}/reply", json={})).status_code == 422
        assert (await client.post(f"/api/coach/messages/{q['id']}/reply", json={"text": "a", "option_index": 0})).status_code == 422


class TestReview:
    @pytest_asyncio.fixture
    async def done(self, workout):
        workout.completed_at = datetime.now(timezone.utc)
        await workout.save()
        return workout

    REVIEW = {"bullets": [
        {"type": "good", "text": "Bench volume up."},
        {"type": "warn", "text": "RPE 10 on the last set."},
        {"type": "next", "text": "Stay at 60 kg."},
    ]}

    async def test_review_created_and_idempotent(self, client, fake_llm, done):
        fake_llm.push(self.REVIEW)
        a = await client.post(f"/api/coach/workouts/{done.id}/review")
        assert a.status_code == 200
        assert [b["type"] for b in a.json()["bullets"]] == ["good", "warn", "next"]
        assert a.json()["feel"] is None
        b = await client.post(f"/api/coach/workouts/{done.id}/review")
        assert b.json()["id"] == a.json()["id"] and len(fake_llm.calls) == 1
        assert (await client.get(f"/api/coach/workouts/{done.id}/review")).json()["id"] == a.json()["id"]
        assert await CoachReview.find_all().count() == 1

    async def test_review_context_has_next_time_suggestion(self, client, fake_llm, done):
        fake_llm.push(self.REVIEW)
        await client.post(f"/api/coach/workouts/{done.id}/review")
        ctx = fake_llm.calls[0]["ctx"]
        assert "rule_based_next_time" in ctx and ctx["duration_min"] == 10
        assert "POST-WORKOUT REVIEW" in fake_llm.calls[0]["system"]

    async def test_review_has_room_for_thinking(self, client, fake_llm, done):
        """Sonnet 5.5 adaptive thinking cut 9/12 real reviews at 800 tokens."""
        from app.coach.routes import REVIEW_MAX_TOKENS
        fake_llm.push(self.REVIEW)
        await client.post(f"/api/coach/workouts/{done.id}/review")
        assert fake_llm.calls[0]["max_tokens"] == REVIEW_MAX_TOKENS >= 2500

    async def test_review_requires_finished_workout(self, client, fake_llm, workout):
        assert (await client.post(f"/api/coach/workouts/{workout.id}/review")).status_code == 409

    async def test_review_failure_is_204_and_retryable(self, client, fake_llm, done):
        fake_llm.push(None)
        assert (await client.post(f"/api/coach/workouts/{done.id}/review")).status_code == 204
        fake_llm.push({"bullets": [{"type": "good", "text": "only one"}]})
        assert (await client.post(f"/api/coach/workouts/{done.id}/review")).status_code == 204
        fake_llm.push(self.REVIEW)
        assert (await client.post(f"/api/coach/workouts/{done.id}/review")).status_code == 200

    async def test_feel_saved_and_used_later(self, client, fake_llm, done):
        fake_llm.push(self.REVIEW)
        await client.post(f"/api/coach/workouts/{done.id}/review")
        r = await client.put(f"/api/coach/workouts/{done.id}/review/feel", json={"feel": "more"})
        assert r.json()["feel"] == "more"
        assert (await client.put(f"/api/coach/workouts/{done.id}/review/feel", json={"feel": "bad"})).status_code == 422
        # next workout's tip sees it
        w2 = Workout(user_id=DEV_USER_ID, sets=[_ws(Exercise(name="x", muscle_group="m", equipment="Barbell"), 1, 50.0, 5)])
        await w2.insert()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{w2.id}/tip", json={"exercise_id": w2.sets[0].exercise_id, "last_set_id": w2.sets[0].id})
        assert fake_llm.calls[-1]["ctx"]["recent_feel"] == ["more"]

    async def test_feel_without_review_404(self, client, fake_llm, done):
        assert (await client.put(f"/api/coach/workouts/{done.id}/review/feel", json={"feel": "ok"})).status_code == 404


class TestPreWorkout:
    async def _past(self, test_user, program, bench):
        w = Workout(user_id=test_user.id, program_id=program.id, program_version=1,
                    completed_at=datetime.now(timezone.utc) - timedelta(days=2),
                    sets=[_ws(bench, 1, 60.0, 8)])
        await w.insert()
        return w

    async def test_no_history_204(self, client, fake_llm, program):
        assert (await client.get(f"/api/coach/pre-workout?program_id={program.id}")).status_code == 204
        assert fake_llm.calls == []

    async def test_note_cached_until_new_workout(self, client, fake_llm, test_user, program, bench):
        past = await self._past(test_user, program, bench)
        fake_llm.push({"silent": False, "kind": "tip", "text": "Last time RPE 10 on bench; start at 60."})
        a = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        b = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        assert a.status_code == 200 and a.json()["kind"] == "pre_workout" and a.json()["workout_id"] is None
        assert a.json()["id"] == b.json()["id"] and len(fake_llm.calls) == 1
        # a newer finished workout invalidates the cache
        newer = Workout(user_id=test_user.id, program_id=program.id, completed_at=datetime.now(timezone.utc), sets=[_ws(bench, 1, 62.5, 8)])
        await newer.insert()
        fake_llm.push({"silent": False, "kind": "tip", "text": "Nice, 62.5 again."})
        c = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        assert c.json()["id"] != a.json()["id"] and past.id != newer.id

    async def test_silent_is_cached_as_nothing(self, client, fake_llm, test_user, program, bench):
        await self._past(test_user, program, bench)
        fake_llm.push({"silent": True})
        assert (await client.get(f"/api/coach/pre-workout?program_id={program.id}")).status_code == 204
        assert (await client.get(f"/api/coach/pre-workout?program_id={program.id}")).status_code == 204
        assert len(fake_llm.calls) == 1


class TestUsage:
    async def test_legacy_messages_and_reviews_still_counted(self, client, fake_llm, test_user):
        await CoachMessage(user_id=test_user.id, kind="tip", role="coach", text="a", usage=USAGE).insert()
        await CoachMessage(user_id=test_user.id, kind="question", role="coach", text="b", usage=USAGE).insert()
        await CoachMessage(user_id=test_user.id, kind="reply", role="user", text="c").insert()
        await CoachReview(user_id=test_user.id, workout_id="w", bullets=[], usage=Usage(input_tokens=2000, output_tokens=150)).insert()
        old = CoachMessage(user_id=test_user.id, kind="tip", role="coach", text="old", usage=USAGE,
                           created_at=datetime.now(timezone.utc) - timedelta(days=60))
        await old.insert()
        data = (await client.get("/api/coach/usage?days=30")).json()
        assert data["total"] == {"calls": 3, "input_tokens": 4400, "output_tokens": 270, "cache_read": 1800, "cache_creation": 0}
        assert set(data["by_kind"]) == {"tip", "review"}

    async def test_counts_silent_and_error_calls_and_cost(self, client, fake_llm, test_user, workout, bench):
        fake_llm.push({"silent": True}, usage=Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read=1_000_000, cache_creation=1_000_000))
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204
        data = (await client.get("/api/coach/usage")).json()
        assert await CoachMessage.find_all().count() == 0
        assert data["total"]["calls"] == 1 and data["total"]["input_tokens"] == 1_000_000
        assert data["by_kind"]["tip"]["calls"] == 1
        assert data["by_outcome"]["silent"]["calls"] == 1
        # 2.0 + 1.0 (0.1M out * 10) + 2.5 + 0.10 = 5.6
        assert data["by_outcome"]["silent"]["cost_usd"] == pytest.approx(5.6)
        assert data["cost_usd"] == pytest.approx(5.6)

    async def test_only_own_calls(self, client, fake_llm, db):
        await CoachCall(user_id="someone-else", endpoint="tip", outcome="said", usage=USAGE).insert()
        await CoachCall(user_id=DEV_USER_ID, endpoint="tip", outcome="error", usage=Usage()).insert()
        await CoachCall(user_id=DEV_USER_ID, endpoint="tip", outcome="limit").insert()
        data = (await client.get("/api/coach/usage")).json()
        assert data["total"]["calls"] == 1  # limit made no model call
        assert data["by_outcome"]["limit"]["calls"] == 1 and "said" not in data["by_outcome"]


class TestCallLog:
    async def _calls(self):
        return await CoachCall.find_all().sort([("created_at", 1)]).to_list()

    async def test_said_and_cached(self, client, fake_llm, workout, bench):
        fake_llm.push(SAY)
        assert (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).status_code == 200
        assert (await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))).status_code == 200
        said, cached = await self._calls()
        assert (said.endpoint, said.outcome, said.usage, said.workout_id) == ("tip", "said", USAGE, workout.id)
        assert said.duration_ms == 5 and said.error_type is None
        assert (cached.outcome, cached.usage) == ("cached", Usage())

    async def test_silent_header_and_row(self, client, fake_llm, workout, bench):
        fake_llm.push({"silent": True})
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "silent"
        (c,) = await self._calls()
        assert c.outcome == "silent" and c.usage == USAGE

    async def test_error_header_and_row_without_text(self, client, fake_llm, workout, bench):
        fake_llm.push(None)
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "error"
        (c,) = await self._calls()
        assert c.outcome == "error" and c.error_type == "TimeoutError"

    async def test_limit(self, client, fake_llm, workout, bench, test_user, monkeypatch):
        monkeypatch.setattr(config, "COACH_MAX_TIPS_PER_WORKOUT", 1)
        await CoachMessage(user_id=test_user.id, workout_id=workout.id, kind="tip", role="coach", text="x").insert()
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "limit"
        (c,) = await self._calls()
        assert c.outcome == "limit" and c.usage == Usage() and fake_llm.calls == []

    async def test_disabled(self, client, workout, bench, program, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
        r = await client.post(f"/api/coach/workouts/{workout.id}/tip", json=tip_req(workout, bench))
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "disabled"
        r = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "disabled"
        assert [c.outcome for c in await self._calls()] == ["disabled", "disabled"]

    async def test_reply_review_pre_workout_rows(self, client, fake_llm, workout, program, test_user):
        q = CoachMessage(user_id=test_user.id, workout_id=workout.id, kind="tip", role="coach", text="q")
        await q.insert()
        fake_llm.push({"silent": True})
        r = await client.post(f"/api/coach/messages/{q.id}/reply", json={"text": "hi"})
        assert r.status_code == 200 and r.json()["coach_reply"] is None
        workout.completed_at = datetime.now(timezone.utc)
        await workout.save()
        fake_llm.push(None)
        r = await client.post(f"/api/coach/workouts/{workout.id}/review")
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "error"
        fake_llm.push({"silent": True})
        r = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        assert r.status_code == 204 and r.headers["x-coach-outcome"] == "silent"
        r = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        assert r.headers["x-coach-outcome"] == "silent"  # cached "nothing to say"
        got = [(c.endpoint, c.outcome) for c in await self._calls()]
        assert got == [("reply", "silent"), ("review", "error"), ("pre_workout", "silent"), ("pre_workout", "cached")]


class TestLLMWrapper:
    """llm.generate against a fake Anthropic client."""

    def _client(self, behavior):
        calls = []

        async def create(**kwargs):
            calls.append(kwargs)
            return behavior()

        return SimpleNamespace(messages=SimpleNamespace(create=create)), calls

    async def test_request_shape_and_usage(self, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
        block = SimpleNamespace(type="text", text='{"silent": true}')
        resp = SimpleNamespace(
            content=[block],
            usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=7, cache_creation_input_tokens=3),
        )
        fake, calls = self._client(lambda: resp)
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        from app.coach.prompts import TIP_TOOL
        result = await llm.generate("SYS", "{}", TIP_TOOL)
        assert result.data == {"silent": True}
        assert result.usage == Usage(input_tokens=10, output_tokens=5, cache_read=7, cache_creation=3)
        kw = calls[0]
        assert kw["model"] == config.COACH_MODEL
        assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
        # Sonnet 5.5 rejects forced tool use: the shape goes through structured outputs.
        assert "tool_choice" not in kw and "tools" not in kw
        fmt = kw["output_config"]["format"]
        assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False

    async def test_non_json_text_is_invalid_response(self, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
        from app.coach.prompts import TIP_TOOL

        resp = SimpleNamespace(content=[SimpleNamespace(type="text", text="not json")], usage=SimpleNamespace())
        fake, _ = self._client(lambda: resp)
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        r = await llm.generate("S", "{}", TIP_TOOL)
        assert r.data is None and r.error_type == "InvalidResponse"

    async def test_cut_off_answer_is_max_tokens(self, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
        from app.coach.prompts import REVIEW_TOOL

        resp = SimpleNamespace(content=[SimpleNamespace(type="text", text='{"bullets": [')], usage=SimpleNamespace(),
                               stop_reason="max_tokens")
        fake, _ = self._client(lambda: resp)
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        r = await llm.generate("S", "{}", REVIEW_TOOL)
        assert r.data is None and r.error_type == "MaxTokens"

    async def test_errors_and_timeouts_report_error_type(self, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
        from app.coach.prompts import TIP_TOOL

        def boom():
            raise TimeoutError("slow")

        fake, _ = self._client(boom)
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        r = await llm.generate("S", "{}", TIP_TOOL)
        assert r.data is None and r.error_type == "TimeoutError" and r.usage == Usage()
        assert "slow" not in repr(r)  # class name only, never the message

        fake, _ = self._client(lambda: SimpleNamespace(content=[], usage=None))
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        assert (await llm.generate("S", "{}", TIP_TOOL)).data is None

    async def test_unusable_answer_keeps_usage(self, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
        from app.coach.prompts import TIP_TOOL

        resp = SimpleNamespace(
            content=[SimpleNamespace(type="text", text="oops")],
            usage=SimpleNamespace(input_tokens=11, output_tokens=2),
        )
        fake, _ = self._client(lambda: resp)
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        r = await llm.generate("S", "{}", TIP_TOOL)
        assert r.data is None and r.usage.input_tokens == 11

    async def test_disabled_makes_no_client(self, monkeypatch):
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
        monkeypatch.setattr(llm, "_get_client", lambda: (_ for _ in ()).throw(AssertionError("client built")))
        from app.coach.prompts import TIP_TOOL
        r = await llm.generate("S", "{}", TIP_TOOL)
        assert r.data is None and r.error_type == "Disabled"


class TestContextSize:
    """The context must stay compact and still carry everything the prompt relies on."""

    TIP_MAX_CHARS = 4000
    REVIEW_MAX_CHARS = 7000
    PRE_MAX_CHARS = 6000

    @pytest_asyncio.fixture
    async def big(self, test_user):
        """8 exercises (2 supersets, one assisted), 4 sets each, 5 past sessions, half logged today."""
        import random

        rnd = random.Random(1)
        exes = []
        for i in range(8):
            ex = Exercise(
                name=f"Exercise number {i}", muscle_group="Chest", equipment=["Barbell", "Dumbbell", "Cable", "Machine"][i % 4],
                is_assisted=(i == 7),
            )
            await ex.insert()
            exes.append(ex)
        groups = [None, None, "A", "A", "B", "B", None, None]
        program = Program(
            user_id=test_user.id, name="Big day",
            exercises=[
                ProgramExercise(
                    exercise_id=e.id, exercise_name=e.name, exercise_equipment=e.equipment, superset_group=groups[i], order=i + 1,
                    sets=[ProgramSet(set_number=n, target_reps=10, target_weight_kg=40.0 + 5 * i) for n in range(1, 5)],
                )
                for i, e in enumerate(exes)
            ],
        )
        await program.insert()
        now = datetime.now(timezone.utc)

        def sets_for(start, bump, only_first_half=False):
            out, t = [], start
            for i, e in enumerate(exes):
                if only_first_half and i >= 4:
                    break
                for n in range(1, 5):
                    t += timedelta(seconds=rnd.randint(60, 140))
                    out.append(_ws(e, n, 40.0 + 5 * i + bump, rnd.randint(8, 12), rpe=rnd.randint(6, 10), group=groups[i], at=t))
            return out

        past = []
        for k in range(5):
            start = now - timedelta(days=3 * (k + 1), minutes=60)
            w = Workout(user_id=test_user.id, program_id=program.id, program_version=1, started_at=start,
                        completed_at=start + timedelta(minutes=55), sets=sets_for(start, -2.5 * k))
            await w.insert()
            past.append(w)
        start = now - timedelta(minutes=50)
        current = Workout(user_id=test_user.id, program_id=program.id, program_version=1, started_at=start,
                          sets=sets_for(start, 2.5, only_first_half=True))
        await current.insert()
        await CoachMessage(user_id=test_user.id, workout_id=current.id, kind="tip", role="coach", text="Hold 60.").insert()
        await Setting(user_id=test_user.id, key="language", value="ru").insert()
        await CoachReview(user_id=test_user.id, workout_id=past[0].id, bullets=[], feel="ok").insert()
        return {"exes": exes, "program": program, "past": past, "current": current}

    async def test_tip_context_is_compact_and_complete(self, client, fake_llm, big):
        cur, exes = big["current"], big["exes"]
        # last logged set is in the first superset-B exercise block? use superset A (exes[2], exes[3])
        a_last = [s for s in cur.sets if s.superset_group == "A"][-1]
        fake_llm.push({"silent": True})
        r = await client.post(f"/api/coach/workouts/{cur.id}/tip", json={"superset_group": "A", "last_set_id": a_last.id})
        assert r.status_code in (200, 204)
        raw = json.dumps(fake_llm.calls[0]["ctx"], ensure_ascii=False, separators=(",", ":"))
        assert len(raw) < self.TIP_MAX_CHARS
        ctx = fake_llm.calls[0]["ctx"]
        for key in ("language", "recent_feel", "coach_messages_this_workout", "focus", "exercises", "workout_sets_so_far", "tips_used"):
            assert key in ctx
        refs = ctx["exercises"]
        focus = ctx["focus"]
        assert focus["superset_group"] == "A"
        assert {refs[e["ex"]]["id"] for e in focus["exercises"]} == {exes[2].id, exes[3].id}
        assert all(e["rule_based_suggestion"] for e in focus["exercises"])
        assert all(len(e["history_last_sessions"]) <= 3 for e in focus["exercises"])
        assert all(refs[e["ex"]]["superset_group"] == "A" and "increment_kg" in refs[e["ex"]] for e in focus["exercises"])
        # sets only for the focus exercises, the rest is a digest
        focus_aliases = {e["ex"] for e in focus["exercises"]}
        assert {line.split("#")[0] for line in ctx["workout_sets_so_far"]} == focus_aliases
        assert len(ctx["other_done"]) == 2  # exes[0], exes[1] done earlier
        assert ctx["recent_feel"] == ["ok"] and ctx["language"] == "ru"

    async def test_tip_context_keeps_assisted_flag(self, client, fake_llm, big):
        cur, exes = big["current"], big["exes"]
        extra = _ws(exes[7], 1, 30.0, 8)
        cur.sets.append(extra)
        await cur.save()
        fake_llm.push({"silent": True})
        await client.post(f"/api/coach/workouts/{cur.id}/tip", json={"exercise_id": exes[7].id, "last_set_id": extra.id})
        ctx = fake_llm.calls[0]["ctx"]
        assert ctx["exercises"][ctx["focus"]["exercises"][0]["ex"]]["is_assisted"] is True

    async def test_review_context_is_compact_and_complete(self, client, fake_llm, big):
        cur = big["current"]
        cur.sets = cur.sets  # first half only is fine for a review
        cur.completed_at = datetime.now(timezone.utc)
        await cur.save()
        fake_llm.push(TestReview.REVIEW)
        await client.post(f"/api/coach/workouts/{cur.id}/review")
        ctx = fake_llm.calls[0]["ctx"]
        assert len(json.dumps(ctx, ensure_ascii=False, separators=(",", ":"))) < self.REVIEW_MAX_CHARS
        for key in ("language", "recent_feel", "coach_messages_this_workout", "rule_based_next_time", "duration_min", "workout_sets", "exercises"):
            assert key in ctx
        assert len(ctx["workout_sets"]) == len(cur.sets)  # whole current workout
        assert all(len(v) <= 2 for v in ctx["history_previous_sessions"].values())

    async def test_pre_workout_context_is_compact_and_complete(self, client, fake_llm, big):
        program = big["program"]
        fake_llm.push({"silent": True})
        r = await client.get(f"/api/coach/pre-workout?program_id={program.id}")
        assert r.status_code == 204
        ctx = fake_llm.calls[0]["ctx"]
        assert len(json.dumps(ctx, ensure_ascii=False, separators=(",", ":"))) < self.PRE_MAX_CHARS
        for key in ("language", "recent_feel", "rule_based_next_time", "last_session_sets", "plan", "exercises"):
            assert key in ctx
        assert ctx["last_session"] == "-3d"
        assert all(len(v) == 1 for v in ctx["history_previous_sessions"].values())  # one session before the last
        assert any(v.get("is_assisted") for v in ctx["exercises"].values())
        assert {v.get("superset_group") for v in ctx["exercises"].values()} >= {"A", "B"}

    def test_system_prompt_is_static(self):
        """Dynamic text in the cached system prompt would defeat prompt caching."""
        from app.coach import prompts

        assert prompts.SYSTEM_PROMPT == prompts.SYSTEM_PROMPT
        for needle in ("2026", "2025", "{", "}"):
            assert needle not in prompts.SYSTEM_PROMPT.replace('{type:"prefill", exercise_id, weight_kg, reps}', "")
