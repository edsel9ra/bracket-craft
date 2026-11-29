from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class PasswordProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["password"]
    password: SecretStr = Field(min_length=1, max_length=128)


class SetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first: PasswordProof


class SetupConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: SecretStr


class TotpStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool
    required: bool
    setup_pending: bool
    google_reauth_ready: bool


class SetupMaterial(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manual_key: str
    qr_image: str


class RecoveryCodes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_codes: list[str]
