from pydantic import BaseModel


class EmailVerificationStatus(BaseModel):
    verified: bool
