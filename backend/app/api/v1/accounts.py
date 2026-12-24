from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.account import Account
from app.schemas.account import AccountOut, LoginSessionOut, VerifySessionOut
from app.services import login_service, verify_service

router = APIRouter(prefix="/accounts", tags=["accounts"])


def _to_out(account: Account) -> AccountOut:
    return AccountOut(
        id=account.id,
        nickname=account.nickname,
        status=account.status,
        risk_level=account.risk_level,
        has_cookie=bool(account.cookie),
        has_storage_state=bool(account.storage_state),
        last_used_at=account.last_used_at,
        created_at=account.created_at,
    )


def _verify_out(session: verify_service.VerifySession) -> VerifySessionOut:
    return VerifySessionOut(
        session_id=session.id,
        account_id=session.account_id,
        status=session.status,
        message=session.message,
    )


def _session_out(session: login_service.LoginSession) -> LoginSessionOut:
    return LoginSessionOut(
        session_id=session.id,
        status=session.status,
        message=session.message,
        qr_image=session.qr_image,
        account_id=session.account_id,
        expires_in=settings.login_session_ttl,
    )


@router.get("", response_model=list[AccountOut])
def list_accounts(db: Session = Depends(get_db)) -> list[AccountOut]:
    accounts = db.scalars(select(Account).order_by(Account.id.desc())).all()
    return [_to_out(item) for item in accounts]


@router.post("/qr-login", response_model=LoginSessionOut)
def start_qr_login() -> LoginSessionOut:
    return _session_out(login_service.start_login_session())


@router.get("/qr-login/{session_id}", response_model=LoginSessionOut)
def get_qr_login(session_id: str) -> LoginSessionOut:
    session = login_service.get_login_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
    return _session_out(session)


@router.delete("/qr-login/{session_id}")
def cancel_qr_login(session_id: str) -> dict:
    if not login_service.cancel_login_session(session_id):
        raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
    return {"status": "cancelled"}


@router.post("/{account_id}/verify", response_model=VerifySessionOut)
def start_verify(
    account_id: int, aweme_id: str | None = None, db: Session = Depends(get_db)
) -> VerifySessionOut:
    """手动触发风控验证：弹出有头浏览器，等待用户完成滑块后自动恢复账号。"""
    if db.get(Account, account_id) is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        return _verify_out(verify_service.start_verify_session(account_id, aweme_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/verify/{session_id}", response_model=VerifySessionOut)
def get_verify(session_id: str) -> VerifySessionOut:
    session = verify_service.get_verify_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="验证会话不存在或已过期")
    return _verify_out(session)


@router.post("/verify/{session_id}/cancel")
def cancel_verify(session_id: str) -> dict:
    if not verify_service.cancel_verify_session(session_id):
        raise HTTPException(status_code=404, detail="验证会话不存在或已过期")
    return {"status": "cancelled"}


@router.delete("/{account_id}")
def delete_account(account_id: int, db: Session = Depends(get_db)) -> dict:
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    db.delete(account)
    db.commit()
    return {"status": "deleted"}


@router.post("/{account_id}/enable")
def enable_account(account_id: int, db: Session = Depends(get_db)) -> dict:
    """手动解冻账号，重新加入可用账号池。"""
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    account.status = "active"
    account.risk_level = 0
    db.commit()
    return {"status": "enabled"}
