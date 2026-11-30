from fastapi import HTTPException


class TotpRequired(HTTPException):
    code = "TOTP_REQUIRED"

    def __init__(self):
        super().__init__(status_code=403, detail="El segundo factor es obligatorio para esta cuenta")
