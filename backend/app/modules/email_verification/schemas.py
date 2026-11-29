from pydantic import BaseModel, ConfigDict, SecretStr


class EmailVerificationStatus(BaseModel):
    verified: bool


class EmailVerificationConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: SecretStr | None = None
