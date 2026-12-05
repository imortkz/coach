"""Request/response schemas for the coach API."""

from datetime import datetime

from pydantic import BaseModel, model_validator

from app.coach.models import CoachOption, Feel, MessageKind, MessageRole, ReviewBullet


class CoachStatus(BaseModel):
    enabled: bool


class TipRequest(BaseModel):
    exercise_id: str | None = None
    superset_group: str | None = None
    last_set_id: str

    @model_validator(mode="after")
    def _need_target(self):
        if not self.exercise_id and not self.superset_group:
            raise ValueError("exercise_id or superset_group is required")
        return self


class CoachMessageRead(BaseModel):
    id: str
    workout_id: str | None
    program_id: str | None
    kind: MessageKind
    role: MessageRole
    text: str
    options: list[CoachOption]
    chosen_option: int | None
    created_at: datetime


class ReplyRequest(BaseModel):
    option_index: int | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.option_index is None) == (self.text is None):
            raise ValueError("provide exactly one of option_index or text")
        if self.text is not None and not self.text.strip():
            raise ValueError("text must not be empty")
        return self


class ReplyResponse(BaseModel):
    reply: CoachMessageRead
    coach_reply: CoachMessageRead | None = None


class ReviewRead(BaseModel):
    id: str
    workout_id: str
    bullets: list[ReviewBullet]
    feel: Feel | None
    created_at: datetime


class FeelUpdate(BaseModel):
    feel: Feel


class UsageTotals(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_creation: int = 0


class CallStats(UsageTotals):
    cost_usd: float = 0.0


class UsageResponse(BaseModel):
    """`total` / `by_kind` keep their shape (and now count every model call,
    including silent and failed ones). `by_kind` keys: tip | reply | review |
    pre_workout (question is no longer separate: it is a tip the model chose to
    phrase as a question). New: `by_outcome` (calls per outcome, tokens only for
    outcomes that called the model), `cost_usd` (estimate)."""

    days: int
    total: UsageTotals
    by_kind: dict[str, UsageTotals]
    by_outcome: dict[str, CallStats] = {}
    cost_usd: float = 0.0

