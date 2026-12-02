from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.modules.identity.schemas import TokenResponse


class PasswordProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["password"]
    password: SecretStr = Field(min_length=1, max_length=128)


class GoogleReauthProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["google"]


class MicrosoftReauthProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["microsoft"]


FirstFactorProof = Annotated[PasswordProof | GoogleReauthProof | MicrosoftReauthProof, Field(discriminator="type")]


class SetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first: FirstFactorProof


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


class LoginPending(BaseModel):
    next: Literal["totp"] = "totp"


class ChallengeStatus(BaseModel):
    step: Literal["verify", "setup"]


class TotpProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["totp"]
    code: SecretStr


class RecoveryProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["recovery"]
    code: SecretStr


SecondFactorProof = Annotated[TotpProof | RecoveryProof, Field(discriminator="type")]


class ChallengeVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proof: SecondFactorProof


class ManageFactorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first: FirstFactorProof
    proof: SecondFactorProof


class LostDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_code: SecretStr


class ChallengeSession(TokenResponse):
    return_destination: str | None = None
