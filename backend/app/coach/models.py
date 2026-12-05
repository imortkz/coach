"""Coach Beanie documents — new collections only, nothing existing is touched."""

import uuid
from datetime import datetime, timezone
from typing import Literal

from beanie import Document
from pydantic import BaseModel, Field
from pymongo import ASCENDING, IndexModel

MessageKind = Literal["pre_workout", "tip", "question", "review", "reply"]
MessageRole = Literal["coach", "user"]
Feel = Literal["drained", "ok", "more"]


class PrefillAction(BaseModel):
    """Ask the frontend to pre-fill the next set's inputs. Never writes data."""
    type: Literal["prefill"] = "prefill"
    exercise_id: str
    weight_kg: float | None = None
    reps: int | None = None


class CoachOption(BaseModel):
    label: str
    action: PrefillAction | None = None


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_creation: int = 0


class CoachMessage(Document):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    workout_id: str | None = None  # None for pre-workout notes
    program_id: str | None = None  # set for pre-workout notes
    source_workout_id: str | None = None  # pre-workout: last workout the note is based on
    last_set_id: str | None = None  # tip: the set that started the rest
    kind: MessageKind
    role: MessageRole
    text: str = ""
    options: list[CoachOption] = []
    chosen_option: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    usage: Usage = Field(default_factory=Usage)

    class Settings:
        name = "coach_messages"
        indexes = [
            IndexModel([("user_id", ASCENDING), ("workout_id", ASCENDING), ("created_at", ASCENDING)]),
            IndexModel([("user_id", ASCENDING), ("program_id", ASCENDING)]),
        ]


class ReviewBullet(BaseModel):
    type: Literal["good", "warn", "next"]
    text: str


class CoachReview(Document):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    workout_id: str
    bullets: list[ReviewBullet] = []
    feel: Feel | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    usage: Usage = Field(default_factory=Usage)

    class Settings:
        name = "coach_reviews"
        indexes = [
            IndexModel(
                [("user_id", ASCENDING), ("workout_id", ASCENDING)],
                name="coach_review_user_workout",
                unique=True,
            ),
        ]
