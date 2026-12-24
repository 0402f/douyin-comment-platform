from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import Account, Proxy


def pick_account(db: Session) -> Account | None:
    """取最久未使用的可用账号，并把使用时间刷新为当前。"""
    account = db.scalars(
        select(Account)
        .where(Account.status == "active")
        .order_by(Account.last_used_at.is_(None).desc(), Account.last_used_at.asc())
        .limit(1)
    ).first()
    if account is not None:
        account.last_used_at = datetime.now()
        db.commit()
    return account


def pick_accounts(db: Session, limit: int = 4) -> list[Account]:
    """取最久未使用的若干可用账号，用于多账号并发采集。"""
    accounts = list(
        db.scalars(
            select(Account)
            .where(Account.status == "active")
            .order_by(Account.last_used_at.is_(None).desc(), Account.last_used_at.asc())
            .limit(limit)
        ).all()
    )
    if accounts:
        now = datetime.now()
        for account in accounts:
            account.last_used_at = now
        db.commit()
    return accounts


def pick_proxy(db: Session) -> str | None:
    """取失败次数最少的可用代理。"""
    proxy = db.scalars(
        select(Proxy).where(Proxy.status == "active").order_by(Proxy.fail_count.asc()).limit(1)
    ).first()
    return proxy.url if proxy is not None else None


def freeze_account(db: Session, account: Account | None, reason: str = "") -> None:
    """命中风控时冻结账号，避免污染后续任务。"""
    if account is None:
        return
    account.status = "frozen"
    account.risk_level += 1
    db.commit()
