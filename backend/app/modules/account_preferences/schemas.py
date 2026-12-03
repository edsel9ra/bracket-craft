from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


Theme = Literal["dark", "light", "system"]
Locale = Literal["es", "en"]


class UpdateAccountPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_user_id: UUID
    theme: Theme | None = None
    locale: Locale | None = None

    @model_validator(mode="after")
    def check_preferences(self) -> UpdateAccountPreferences:
        preferences = self.model_fields_set - {"expected_user_id"}
        if not preferences:
            raise ValueError("Indica al menos una preferencia")
        if any(getattr(self, name) is None for name in preferences):
            raise ValueError("Las preferencias enviadas no pueden ser null")
        return self


class AccountPreferences(BaseModel):
    user_id: UUID
    theme: Theme | None
    locale: Locale | None
    session_remaining_ms: int = Field(ge=0)
