from datetime import datetime

from pydantic import BaseModel


class AccountOut(BaseModel):
    id: int
    nickname: str
    status: str
    risk_level: int
    has_cookie: bool
    has_storage_state: bool
    last_used_at: datetime | None = None
    created_at: datetime


class LoginSessionOut(BaseModel):
    session_id: str
    status: str
    message: str
    qr_image: str | None = None
    account_id: int | None = None
    expires_in: int


class VerifySessionOut(BaseModel):
    session_id: str
    account_id: int
    status: str
    message: str
