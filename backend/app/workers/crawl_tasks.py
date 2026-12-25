import logging
import random
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.crawler import pool
from app.crawler.browser import BrowserChannelError, fetch_comment_page
from app.crawler.client import CrawlError, DouyinClient, RiskControlError, SlideVerifyError
from app.crawler.parser import parse_comment, parse_comment_page
from app.crawler.signer import SignatureError
from app.models.account import Account
from app.models.comment import Comment, ReplyJob, TaskComment
from app.models.task import ShardStatus, Task, TaskShard, TaskStatus
from app.models.video import Video
from app.services import verify_service
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


# 进程内线程执行时，同一任务只允许一个采集线程在跑，避免重复领取同一任务
_runner_lock = threading.Lock()
_active_runners: set[int] = set()
# 运行中的任务被重新投递（如暂停后立刻恢复）时记下来，等旧线程退出后自动再启动一轮
_pending_redispatch: set[int] = set()


def dispatch_task(task_id: int) -> None:
    """按配置执行任务：celery 投递到队列，thread 在本进程后台线程跑。"""
    if settings.task_executor == "celery":
        run_task.delay(task_id)
        return

    with _runner_lock:
        if task_id in _active_runners:
            _pending_redispatch.add(task_id)
            logger.info("任务 %s 已有采集线程在运行，已登记退出后重新投递", task_id)
            return
        _active_runners.add(task_id)

    def _target() -> None:
        try:
            run_task(task_id)
        except Exception:
            logger.exception("任务 %s 执行失败", task_id)
        finally:
            with _runner_lock:
                _active_runners.discard(task_id)
                redispatch = task_id in _pending_redispatch
                _pending_redispatch.discard(task_id)
            if redispatch:
                dispatch_task(task_id)

    threading.Thread(target=_target, name=f"crawl-task-{task_id}", daemon=True).start()


def _task_status(db: Session, task_id: int) -> str | None:
    """直接查询数据库里的任务状态（绕过会话缓存），任务不存在返回 None。"""
    return db.scalar(select(Task.status).where(Task.id == task_id))


def _enter_cooldown(
    db: Session,
    task_id: int,
    reason: str,
    slide: bool = False,
    account=None,
    aweme_id: str | None = None,
) -> bool:
    """命中风控：滑块验证优先弹出有头浏览器让用户手动验证；普通风控进入冷却。

    只有把任务从 running 切到冷却/等待验证的那一次调用生效；连续冷却超过上限
    （期间没有任何进展）时转为 failed。
    """
    if slide and settings.crawl_verify_enabled and account is not None:
        # 只冻结触发验证的账号，其余账号可继续采集；任务挂起等待人工验证
        account.status = "verifying"
        account.risk_level += 1
        result = db.execute(
            update(Task)
            .where(Task.id == task_id, Task.status == TaskStatus.RUNNING.value)
            .values(
                status=TaskStatus.VERIFYING.value,
                cooldown_kind="slide",
                cooldown_until=None,
                error=f"检测到滑块验证（{reason}），请在弹出的浏览器窗口中手动完成验证，完成后自动继续"[:500],
            )
        )
        db.commit()
        if not result.rowcount:
            return False
        try:
            verify_service.start_verify_session(account.id, aweme_id)
        except Exception as exc:
            logger.exception("任务 %s 启动手动验证窗口失败", task_id)
            account.status = "frozen"
            db.execute(
                update(Task)
                .where(Task.id == task_id, Task.status == TaskStatus.VERIFYING.value)
                .values(
                    status=TaskStatus.COOLDOWN.value,
                    cooldown_kind="slide",
                    cooldown_until=datetime.now() + timedelta(seconds=settings.crawl_cooldown_seconds),
                    error=f"启动手动验证窗口失败：{exc}"[:500],
                )
            )
            db.commit()
            return True
        logger.warning("任务 %s 命中滑块验证（%s），已弹出验证窗口", task_id, reason)
        return True

    result = db.execute(
        update(Task)
        .where(Task.id == task_id, Task.status == TaskStatus.RUNNING.value)
        .values(
            status=TaskStatus.COOLDOWN.value,
            cooldown_count=Task.cooldown_count + 1,
            cooldown_kind="slide" if slide else "risk",
        )
    )
    db.commit()
    if not result.rowcount:
        return False

    db.expire_all()
    task = db.get(Task, task_id)
    if task is None:
        return False
    count = task.cooldown_count

    if slide:
        if count > settings.crawl_max_slide_cooldowns:
            task.status = TaskStatus.FAILED.value
            task.cooldown_until = None
            task.error = (
                f"连续 {count} 次命中滑块验证，已停止自动重试，"
                f"请更换网络或账号后重新启动任务：{reason}"
            )[:500]
            db.commit()
            logger.warning(
                "任务 %s 连续 %s 次命中滑块验证，停止自动重试", task_id, count
            )
            return False
        delay = min(
            settings.crawl_slide_cooldown_seconds * count,
            settings.crawl_slide_cooldown_max_seconds,
        )
        task.cooldown_until = datetime.now() + timedelta(seconds=delay)
        task.error = (
            f"检测到滑块验证（{reason}），冷却 {delay} 秒后自动重试（第 {count} 次）；"
            "如持续被拦截请更换网络或账号"
        )[:500]
        db.commit()
        logger.warning("任务 %s 命中滑块验证，冷却 %s 秒后自动重试：%s", task_id, delay, reason)
        return True

    if count > settings.crawl_max_cooldowns:
        task.status = TaskStatus.FAILED.value
        task.cooldown_until = None
        task.error = f"连续 {count} 次命中风控，已停止自动重试：{reason}"[:500]
        db.commit()
        logger.warning("任务 %s 连续 %s 次冷却后仍命中风控，停止自动重试", task_id, count)
        return False

    delay = min(settings.crawl_cooldown_seconds * count, settings.crawl_cooldown_max_seconds)
    task.cooldown_until = datetime.now() + timedelta(seconds=delay)
    task.error = f"命中风控（{reason}），冷却 {delay} 秒后自动继续采集（第 {count} 次）"[:500]
    db.commit()
    logger.warning("任务 %s 命中风控，冷却 %s 秒后自动继续：%s", task_id, delay, reason)
    return True


def _wait_cooldown(db: Session, task_id: int) -> bool:
    """等待冷却结束并切回运行态；期间任务被暂停或删除则返回 False。"""
    while True:
        # 先结束当前事务并清掉对象缓存，否则感知不到暂停/删除/恢复
        db.rollback()
        db.expire_all()
        task = db.get(Task, task_id)
        if task is None or task.status != TaskStatus.COOLDOWN.value:
            return False
        until = task.cooldown_until
        if until is None:
            break
        remaining = (until - datetime.now()).total_seconds()
        if remaining <= 0:
            break
        time.sleep(min(2.0, remaining))
    result = db.execute(
        update(Task)
        .where(Task.id == task_id, Task.status == TaskStatus.COOLDOWN.value)
        .values(
            status=TaskStatus.RUNNING.value,
            cooldown_until=None,
            cooldown_kind=None,
            error=None,
        )
    )
    db.commit()
    return bool(result.rowcount)


def _wait_verifying(db: Session, task_id: int) -> bool:
    """等待手动验证完成：verify_service 验证通过后会把任务切回 running。"""
    while True:
        # expire_on_commit=False 时 rollback 不会刷新已加载对象，需显式 expire
        db.rollback()
        db.expire_all()
        task = db.get(Task, task_id)
        if task is None or task.status != TaskStatus.VERIFYING.value:
            return task is not None and task.status == TaskStatus.RUNNING.value
        time.sleep(1.5)


def _reset_cooldown_progress(db: Session, task_id: int) -> None:
    """采集有进展时清零连续冷却计数，避免偶发风控累计到上限。"""
    db.execute(
        update(Task)
        .where(
            Task.id == task_id,
            Task.cooldown_count > 0,
            Task.status == TaskStatus.RUNNING.value,
        )
        .values(cooldown_count=0, cooldown_kind=None)
    )


@celery_app.task(bind=True, name="crawl.run_task", max_retries=1)
def run_task(self, task_id: int) -> None:
    """任务入口：多账号并发提速，否则单账号串行；命中风控自动冷却后继续采集。"""
    db = SessionLocal()
    client: DouyinClient | None = None
    last_pending_replies: int | None = None
    try:
        while True:
            db.expire_all()
            task = db.get(Task, task_id)
            if task is None:
                return
            if task.status == TaskStatus.COOLDOWN.value:
                # 冷却中：等冷却结束自动继续；期间被暂停或删除则退出
                if not _wait_cooldown(db, task_id):
                    return
                db.expire_all()
                task = db.get(Task, task_id)
                if task is None or task.status != TaskStatus.RUNNING.value:
                    return
            elif task.status == TaskStatus.VERIFYING.value:
                # 等待用户在弹出浏览器里完成滑块验证
                if not _wait_verifying(db, task_id):
                    return
                db.expire_all()
                task = db.get(Task, task_id)
                if task is None or task.status != TaskStatus.RUNNING.value:
                    return
            elif task.status != TaskStatus.RUNNING.value:
                return

            accounts = pool.pick_accounts(db, limit=settings.max_concurrent_accounts)
            if not accounts and not settings.crawl_mock:
                paused = db.execute(
                    update(Task)
                    .where(Task.id == task_id, Task.status == TaskStatus.RUNNING.value)
                    .values(
                        status=TaskStatus.PAUSED.value,
                        error="账号池没有可用账号（均已冻结或等待验证），请在账号池完成验证或扫码登录后恢复任务",
                    )
                )
                db.commit()
                return
            if len(accounts) >= 2:
                _run_parallel(db, task, accounts)
            else:
                account = accounts[0] if accounts else None
                client = DouyinClient(
                    cookie=account.cookie if account is not None else "",
                    storage_state=account.storage_state if account is not None else None,
                    proxy=pool.pick_proxy(db),
                )
                try:
                    shards = db.scalars(
                        select(TaskShard).where(
                            TaskShard.task_id == task_id,
                            TaskShard.status.in_(
                                (ShardStatus.PENDING.value, ShardStatus.RUNNING.value)
                            ),
                        )
                    ).all()
                    for shard in shards:
                        _run_shard(db, task, shard, client, account)
                        if _task_status(db, task_id) != TaskStatus.RUNNING.value:
                            break
                    else:
                        if task.fetch_replies:
                            _run_reply_jobs(db, task, client, account)
                finally:
                    client.close()
                    client = None

            # 结束本轮读事务，确保读到其他线程/会话写入的最新任务状态
            db.rollback()
            status = _task_status(db, task_id)
            if status is None:
                return
            if status in (TaskStatus.COOLDOWN.value, TaskStatus.VERIFYING.value):
                # 命中风控/等待手动验证：回到循环顶部等待结束后自动继续
                continue
            # 一轮采集结束时仍处于运行态且还有待抓回复（如刚暂停又立刻恢复，
            # 线程提前返回导致残留 pending 任务）：继续跑下一轮，而不是把任务标成失败
            pending = _pending_reply_count(db, task_id)
            if status == TaskStatus.RUNNING.value and pending and pending != last_pending_replies:
                last_pending_replies = pending
                continue
            _finish_task(db, task)
            return
    except Exception as exc:
        db.rollback()
        _fail_task(db, task_id, str(exc))
        raise
    finally:
        if client is not None:
            client.close()
        db.close()


def _run_shard(
    db: Session, task: Task, shard: TaskShard, client: DouyinClient, account=None
) -> None:
    shard.status = ShardStatus.RUNNING.value
    shard.started_at = datetime.now()
    shard.error = None
    db.commit()

    try:
        empty_pages = 0
        has_more = False
        via_browser = False
        while task.max_pages <= 0 or shard.page_no < task.max_pages:
            current_status = _task_status(db, task.id)
            if current_status is None:
                # 任务已被删除，停止采集
                return
            if current_status != TaskStatus.RUNNING.value:
                # 被暂停/冷却：把断点留在分片上，恢复后继续
                shard.status = ShardStatus.PENDING.value
                db.commit()
                return

            def on_page(page_no: int, fetched: int) -> None:
                # 浏览器通道每加载一页就刷新分片进度，前端能看到实时变化
                shard.page_no = min(page_no, task.max_pages) if task.max_pages > 0 else page_no
                shard.fetched = fetched
                shard.cursor = fetched
                db.commit()

            # 浏览器兜底通道也需要一个上限，避免无限滚动
            browser_max_pages = task.max_pages if task.max_pages > 0 else 100
            raw, via_browser = _fetch_page(client, shard, account, browser_max_pages, on_page)
            rows, has_more, next_cursor = parse_comment_page(raw, shard.aweme_id)
            if not rows:
                break

            # 记录接口返回的视频评论总数（含回复），供任务详情展示
            raw_total = raw.get("total")
            if not via_browser and isinstance(raw_total, int) and raw_total > 0:
                shard.total_comments = raw_total

            new_count = _upsert_comments(db, rows, task.id, fetch_replies=task.fetch_replies)

            reply_rows: list[dict] = []
            if via_browser:
                # 浏览器通道通过点击「展开回复」已经抓到了二级回复
                for entry in raw.get("replies") or []:
                    item = entry.get("comment") if isinstance(entry, dict) else None
                    if not isinstance(item, dict):
                        continue
                    reply = parse_comment(item, shard.aweme_id, parent_id=entry.get("parent_id"))
                    if reply is not None:
                        reply_rows.append(reply)
                if reply_rows:
                    _upsert_comments(db, reply_rows, task.id, fetch_replies=False)

            if via_browser:
                # 浏览器通道的进度已由回调实时写入，这里只校正最终值
                shard.page_no = max(shard.page_no, 1)
                shard.fetched = len(rows) + len(reply_rows)
            else:
                shard.fetched += len(rows)
                shard.page_no += 1
            shard.cursor = next_cursor
            _reset_cooldown_progress(db, task.id)
            db.commit()

            if not via_browser and task.mode == "incremental":
                # 增量模式：连续两页没有新评论，说明已经追平，提前结束
                if new_count == 0:
                    empty_pages += 1
                    if empty_pages >= 2:
                        break
                else:
                    empty_pages = 0

            # 浏览器通道一次会话已合并多页，直接结束
            if via_browser or not has_more:
                break

        if not via_browser and has_more and task.max_pages > 0 and shard.page_no >= task.max_pages:
            # 达到任务页数上限但接口还有更多数据，提示用户调大页数重新采集
            shard.error = "已达到最大页数上限，可能还有更多评论，可调大最大页数重新采集"

        shard.status = ShardStatus.DONE.value
        shard.finished_at = datetime.now()
        db.commit()
        _refresh_video(db, shard.aweme_id)
    except (RiskControlError, BrowserChannelError, SignatureError) as exc:
        # 命中风控：分片退回待采集（cursor 断点保留），任务进入冷却/等待验证后自动继续
        db.rollback()
        shard.status = ShardStatus.PENDING.value
        db.commit()
        _enter_cooldown(
            db,
            task.id,
            str(exc),
            slide=isinstance(exc, SlideVerifyError),
            account=account,
            aweme_id=shard.aweme_id,
        )
    except Exception as exc:
        shard.status = ShardStatus.FAILED.value
        shard.retry_count += 1
        shard.error = str(exc)[:500]
        db.commit()
        raise


def _fetch_page(
    client: DouyinClient,
    shard: TaskShard,
    account=None,
    max_pages: int = 1,
    on_page=None,
) -> tuple[dict, bool]:
    """优先接口通道，签名缺失或命中风控时降级到浏览器通道。"""
    try:
        return client.fetch_comments(shard.aweme_id, shard.cursor, settings.crawl_page_size), False
    except SlideVerifyError:
        # 滑块验证需要人工处理，不降级到无头浏览器通道
        raise
    except (CrawlError, SignatureError):
        # 当前线程的签名页面与浏览器通道的 Playwright 实例不能同时存在，先关闭
        client.close_signer()
        raw = fetch_comment_page(
            shard.aweme_id,
            cookie=account.cookie if account is not None else None,
            storage_state=account.storage_state if account is not None else None,
            max_pages=max_pages,
            on_page=on_page,
        )
        return raw, True


def _run_parallel(db: Session, task: Task, accounts: list[Account]) -> None:
    """多账号并发：一级评论按页交错分给各账号，回复任务按条分给各账号。"""
    shards = db.scalars(
        select(TaskShard).where(
            TaskShard.task_id == task.id,
            TaskShard.status.in_((ShardStatus.PENDING.value, ShardStatus.RUNNING.value)),
        )
    ).all()
    for shard in shards:
        _run_shard_parallel(db, task, shard, accounts)
        if _task_status(db, task.id) != TaskStatus.RUNNING.value:
            return
    if task.fetch_replies:
        _run_reply_jobs_parallel(db, task, accounts)


def _new_client(db: Session, account: Account) -> DouyinClient:
    return DouyinClient(
        cookie=account.cookie,
        storage_state=account.storage_state,
        proxy=pool.pick_proxy(db),
    )


def _handle_verify(account: Account, aweme_id: str | None, db: Session) -> bool:
    """账号命中滑块验证：弹出有头浏览器等待用户完成，成功后刷新 account 登录态。"""
    db.rollback()
    acc = db.get(Account, account.id)
    if acc is None:
        return False
    acc.status = "verifying"
    acc.risk_level = (acc.risk_level or 0) + 1
    db.commit()
    try:
        verify_service.start_verify_session(acc.id, aweme_id)
    except Exception:
        logger.exception("账号 %s 启动验证窗口失败", account.id)
        acc.status = "frozen"
        db.commit()
        return False

    deadline = time.time() + max(30, settings.crawl_verify_timeout) + 30
    while time.time() < deadline:
        db.expire_all()
        orm_state = db.get(Account, account.id)
        if orm_state is not None and orm_state.status == "active":
            account.cookie = orm_state.cookie
            account.storage_state = orm_state.storage_state
            return True
        session = verify_service.get_account_verify_session(account.id)
        if session is None or session.status in ("success", "timeout", "cancelled", "failed"):
            break
        time.sleep(1.5)
    return False


def _run_shard_parallel(
    db: Session, task: Task, shard: TaskShard, accounts: list[Account]
) -> None:
    """多账号动态分页并发：账号共享页队列，限速与风控按账号独立生效。"""
    shard.status = ShardStatus.RUNNING.value
    shard.started_at = datetime.now()
    shard.error = None
    db.commit()

    task_id = task.id
    max_pages = task.max_pages
    fetch_replies = task.fetch_replies
    aweme_id = shard.aweme_id
    page_size = settings.crawl_page_size
    # 从断点续采，避免冷却/暂停恢复后从第一页重来
    start_page = max(0, shard.cursor // page_size) if shard.cursor else 0

    state = {"next_page": start_page, "fetched": shard.fetched or 0, "total": shard.total_comments or 0, "end": False}
    taken: set[int] = set()
    completed: set[int] = set()
    lock = threading.Lock()
    errors: list[tuple[Exception, Account]] = []

    def take_page() -> int | None:
        with lock:
            if state["end"]:
                return None
            page = state["next_page"]
            if max_pages > 0 and page >= max_pages:
                return None
            state["next_page"] = page + 1
            taken.add(page)
            return page

    def next_contiguous_locked() -> int:
        # 调用方必须已持有 lock（threading.Lock 不可重入）
        page = start_page
        while page in completed:
            page += 1
        return page

    def snapshot() -> tuple[int, int, int]:
        with lock:
            return next_contiguous_locked(), state["fetched"], state["total"]

    def worker(index: int, account: Account) -> None:
        thread_db = SessionLocal()
        client: DouyinClient | None = None
        try:
            client = _new_client(thread_db, account)
            while True:
                if _task_status(thread_db, task_id) != TaskStatus.RUNNING.value:
                    return
                page_index = take_page()
                if page_index is None:
                    return
                cursor = page_index * page_size
                # 命中滑块验证时可用同一账号继续：先手动验证再重试当前页
                verify_attempts = 0
                while True:
                    try:
                        raw = client.fetch_comments(aweme_id, cursor, page_size)
                        break
                    except SlideVerifyError as exc:
                        verify_attempts += 1
                        if (
                            settings.crawl_verify_enabled
                            and verify_attempts <= 2
                            and _handle_verify(account, aweme_id, thread_db)
                        ):
                            client.close()
                            client = _new_client(thread_db, account)
                            continue
                        with lock:
                            errors.append((exc, account))
                        return
                    except (RiskControlError, BrowserChannelError, SignatureError) as exc:
                        with lock:
                            errors.append((exc, account))
                        return
                rows, has_more, _ = parse_comment_page(raw, aweme_id)
                if not rows:
                    with lock:
                        completed.add(page_index)
                        state["end"] = True
                    return
                _upsert_comments(thread_db, rows, task_id, fetch_replies=fetch_replies)
                _reset_cooldown_progress(thread_db, task_id)
                thread_db.commit()
                raw_total = raw.get("total")
                with lock:
                    completed.add(page_index)
                    state["fetched"] += len(rows)
                    if isinstance(raw_total, int) and raw_total > state["total"]:
                        state["total"] = raw_total
                    if not has_more:
                        state["end"] = True
                if not has_more:
                    return
        except Exception as exc:
            with lock:
                errors.append((exc, account))
        finally:
            if client is not None:
                client.close()
            thread_db.close()

    threads = []
    for index, account in enumerate(accounts):
        thread = threading.Thread(
            target=worker,
            args=(index, account),
            name=f"crawl-shard-{shard.id}-{index}",
            daemon=True,
        )
        thread.start()
        threads.append(thread)

    while any(thread.is_alive() for thread in threads):
        time.sleep(1.0)
        pages, fetched, total = snapshot()
        shard.fetched = fetched
        shard.page_no = pages
        shard.cursor = pages * page_size
        if total:
            shard.total_comments = total
        db.commit()

    for thread in threads:
        thread.join()

    pages, fetched, total = snapshot()
    shard.fetched = fetched
    shard.page_no = pages
    shard.cursor = pages * page_size
    if total:
        shard.total_comments = total

    current_status = _task_status(db, task_id)
    if current_status is None:
        return
    if current_status != TaskStatus.RUNNING.value:
        # 暂停 / 冷却 / 删除：保留断点，等恢复后继续
        shard.status = ShardStatus.PENDING.value
        db.commit()
        return

    with lock:
        lost = sorted(taken - completed)
        end_reached = state["end"]
    reached_limit = max_pages > 0 and state["next_page"] >= max_pages

    if lost:
        # 丢失页（账号失败时正在请求的页）回退到最小丢失页，保证不漏采
        resume_page = lost[0]
        shard.page_no = resume_page
        shard.cursor = resume_page * page_size
        db.commit()

    if errors and (lost or not (end_reached or reached_limit)):
        risk_error = next(
            (
                err
                for err, _ in errors
                if isinstance(err, (RiskControlError, BrowserChannelError, SignatureError))
            ),
            None,
        )
        if risk_error is not None:
            shard.status = ShardStatus.PENDING.value
            db.commit()
            _enter_cooldown(db, task_id, str(risk_error), slide=False)
            return
        shard.status = ShardStatus.FAILED.value
        shard.retry_count += 1
        shard.error = str(errors[0][0])[:500]
        db.commit()
        raise errors[0][0]

    if lost:
        # 所有账号正常但存在丢失页：进入冷却后仅重采丢失页
        shard.status = ShardStatus.PENDING.value
        db.commit()
        _enter_cooldown(db, task_id, "部分分页请求失败，冷却后从断点续采")
        return

    if reached_limit and not end_reached:
        shard.error = "已达到最大页数上限，可能还有更多评论，可调大最大页数重新采集"

    shard.status = ShardStatus.DONE.value
    shard.finished_at = datetime.now()
    db.commit()
    _refresh_video(db, shard.aweme_id)


def _run_reply_jobs_parallel(db: Session, task: Task, accounts: list[Account]) -> None:
    """多账号动态领取回复任务，账号命中滑块时弹窗手动验证后重试当前任务。"""
    jobs = db.scalars(
        select(ReplyJob)
        .where(
            ReplyJob.task_id == task.id,
            or_(
                ReplyJob.status.in_(("pending", "running")),
                # 失败的回复任务最多重试 crawl_max_retries 次，避免坏数据反复触发冷却
                and_(
                    ReplyJob.status == "failed",
                    ReplyJob.attempts < settings.crawl_max_retries,
                ),
            ),
        )
        .order_by(ReplyJob.id)
    ).all()
    if not jobs:
        return
    # 上次进程异常退出可能遗留 running 状态，统一重置为 pending
    db.execute(
        update(ReplyJob)
        .where(ReplyJob.task_id == task.id, ReplyJob.status == "running")
        .values(status="pending")
    )
    db.commit()
    job_ids = [job.id for job in jobs]
    task_id = task.id
    state = {"index": 0}
    lock = threading.Lock()
    errors: list[tuple[Exception, Account]] = []

    def take_job() -> int | None:
        with lock:
            if state["index"] >= len(job_ids):
                return None
            job_id = job_ids[state["index"]]
            state["index"] += 1
            return job_id

    def worker(account: Account) -> None:
        thread_db = SessionLocal()
        client: DouyinClient | None = None
        try:
            client = _new_client(thread_db, account)
            consecutive_failures = 0
            processed_since_rest = 0
            while True:
                if _task_status(thread_db, task_id) != TaskStatus.RUNNING.value:
                    return
                job_id = take_job()
                if job_id is None:
                    return
                task_row = thread_db.get(Task, task_id)
                job = thread_db.get(ReplyJob, job_id)
                if task_row is None:
                    return
                if job is None:
                    continue
                verify_attempts = 0
                while True:
                    try:
                        _run_reply_job(thread_db, task_row, job, client)
                        break
                    except SlideVerifyError as exc:
                        verify_attempts += 1
                        if (
                            settings.crawl_verify_enabled
                            and verify_attempts <= 2
                            and _handle_verify(account, job.aweme_id, thread_db)
                        ):
                            client.close()
                            client = _new_client(thread_db, account)
                            continue
                        with lock:
                            errors.append((exc, account))
                        return
                    except (RiskControlError, SignatureError) as exc:
                        with lock:
                            errors.append((exc, account))
                        return
                if job.status == "failed":
                    consecutive_failures += 1
                    if consecutive_failures >= 3:
                        # 连续失败多半也是风控前兆：进入冷却后自动重试，而不是直接结束任务
                        _enter_cooldown(thread_db, task_id, "连续回复抓取失败，疑似风控")
                        return
                else:
                    consecutive_failures = 0
                # 每连续处理一批回复任务就休息一会儿，降低高频请求触发风控的概率
                processed_since_rest += 1
                if processed_since_rest >= settings.crawl_reply_batch_size:
                    processed_since_rest = 0
                    rest = settings.crawl_reply_rest_seconds + random.uniform(0, 5)
                    logger.info(
                        "回复抓取已连续处理 %s 条，休息 %.1f 秒",
                        settings.crawl_reply_batch_size,
                        rest,
                    )
                    time.sleep(rest)
        except Exception as exc:
            with lock:
                errors.append((exc, account))
        finally:
            if client is not None:
                client.close()
            thread_db.close()

    threads = []
    for index, account in enumerate(accounts):
        thread = threading.Thread(
            target=worker,
            args=(account,),
            name=f"crawl-reply-{index}",
            daemon=True,
        )
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join()

    if not errors:
        return
    if _task_status(db, task_id) != TaskStatus.RUNNING.value:
        return
    risk_error = next(
        (
            err
            for err, _ in errors
            if isinstance(err, (RiskControlError, SignatureError))
        ),
        None,
    )
    if risk_error is not None:
        _enter_cooldown(db, task_id, str(risk_error), slide=False)
        return
    raise errors[0][0]


def _run_reply_jobs(db: Session, task: Task, client: DouyinClient, account=None) -> None:
    """逐条处理二级回复任务，cursor 支持断点续采。"""
    jobs = db.scalars(
        select(ReplyJob)
        .where(
            ReplyJob.task_id == task.id,
            or_(
                ReplyJob.status.in_(("pending", "running")),
                and_(
                    ReplyJob.status == "failed",
                    ReplyJob.attempts < settings.crawl_max_retries,
                ),
            ),
        )
        .order_by(ReplyJob.id)
    ).all()

    db.execute(
        update(ReplyJob)
        .where(ReplyJob.task_id == task.id, ReplyJob.status == "running")
        .values(status="pending")
    )
    db.commit()
    for job in jobs:
        if job.status == "running":
            job.status = "pending"
    consecutive_failures = 0
    processed_since_rest = 0
    for job in jobs:
        if _task_status(db, task.id) != TaskStatus.RUNNING.value:
            return
        try:
            _run_reply_job(db, task, job, client)
        except (RiskControlError, SignatureError) as exc:
            _enter_cooldown(
                db,
                task.id,
                str(exc),
                slide=isinstance(exc, SlideVerifyError),
                account=account,
                aweme_id=job.aweme_id,
            )
            return
        if job.status == "failed":
            consecutive_failures += 1
            # 连续失败通常是风控或签名失效：进入冷却后自动继续
            if consecutive_failures >= 3:
                _enter_cooldown(db, task.id, "连续回复抓取失败，疑似风控")
                return
        else:
            consecutive_failures = 0
        # 每连续处理一批回复任务就休息一会儿，降低高频请求触发风控的概率
        processed_since_rest += 1
        if processed_since_rest >= settings.crawl_reply_batch_size:
            processed_since_rest = 0
            rest = settings.crawl_reply_rest_seconds + random.uniform(0, 5)
            logger.info("回复抓取已连续处理 %s 条，休息 %.1f 秒", settings.crawl_reply_batch_size, rest)
            time.sleep(rest)


def _run_reply_job(db: Session, task: Task, job: ReplyJob, client: DouyinClient) -> None:
    """抓取单条一级评论的全部回复；命中风控时抛异常交由上层进入冷却。"""
    job.status = "running"
    job.attempts += 1
    job.error = None
    db.commit()
    try:
        pages = 0
        while pages < settings.crawl_max_reply_pages:
            if _task_status(db, task.id) != TaskStatus.RUNNING.value:
                # 任务被暂停/冷却：保留 cursor 断点，下次继续
                if job.status == "running":
                    job.status = "pending"
                    db.commit()
                return
            raw = client.fetch_replies(
                job.aweme_id, job.parent_comment_id, job.cursor, settings.crawl_page_size
            )
            rows, has_more, next_cursor = parse_comment_page(
                raw, job.aweme_id, parent_id=job.parent_comment_id
            )
            if rows:
                _upsert_comments(db, rows, task.id)
                job.fetched += len(rows)
            job.cursor = next_cursor
            _reset_cooldown_progress(db, task.id)
            db.commit()
            pages += 1
            if not rows or not has_more:
                break
        job.status = "done"
        _reset_cooldown_progress(db, task.id)
        db.commit()
    except (RiskControlError, SignatureError):
        # 风控：该条回复任务退回 pending，上层冷却结束后自动重试
        job.status = "pending"
        job.error = "命中风控，冷却后自动重试"
        db.commit()
        raise
    except CrawlError as exc:
        job.status = "failed"
        job.error = str(exc)[:500]
        db.commit()


def _upsert_comments(
    db: Session, rows: list[dict], task_id: int, fetch_replies: bool = True
) -> int:
    """按 comment_id 幂等写入评论，建立任务关联并为带回复的一级评论创建回复任务。

    返回本次新增的评论数（用于增量模式判断）。
    """
    if not rows:
        return 0
    # 任务可能在采集过程中被删除，避免继续写入孤儿评论与任务关联
    if db.scalar(select(Task.id).where(Task.id == task_id)) is None:
        return 0

    comment_ids = [row["comment_id"] for row in rows]
    existing = set(
        db.scalars(select(Comment.comment_id).where(Comment.comment_id.in_(comment_ids))).all()
    )
    new_count = len([cid for cid in comment_ids if cid not in existing])

    stmt = mysql_insert(Comment).values(rows)
    stmt = stmt.on_duplicate_key_update(
        content=stmt.inserted.content,
        digg_count=stmt.inserted.digg_count,
        reply_count=stmt.inserted.reply_count,
        ip_label=stmt.inserted.ip_label,
        is_author=stmt.inserted.is_author,
        is_hot=stmt.inserted.is_hot,
        user_name=stmt.inserted.user_name,
        user_avatar=stmt.inserted.user_avatar,
        user_unique_id=stmt.inserted.user_unique_id,
        user_sec_uid=stmt.inserted.user_sec_uid,
        user_signature=stmt.inserted.user_signature,
        reply_to_comment_id=stmt.inserted.reply_to_comment_id,
        reply_to_user_name=stmt.inserted.reply_to_user_name,
        images=stmt.inserted.images,
        sticker=stmt.inserted.sticker,
        raw=stmt.inserted.raw,
        collected_at=func.now(),
    )
    db.execute(stmt)

    links = [{"task_id": task_id, "comment_id": row["comment_id"]} for row in rows]
    link_stmt = mysql_insert(TaskComment).values(links)
    link_stmt = link_stmt.on_duplicate_key_update(comment_id=link_stmt.inserted.comment_id)
    db.execute(link_stmt)

    reply_parents = (
        [
            {
                "task_id": task_id,
                "aweme_id": row["aweme_id"],
                "parent_comment_id": row["comment_id"],
                "cursor": 0,
                "fetched": 0,
                "status": "pending",
                "attempts": 0,
            }
            for row in rows
            if row.get("parent_id") is None and (row.get("reply_count") or 0) > 0
        ]
        if fetch_replies
        else []
    )
    if reply_parents:
        job_stmt = mysql_insert(ReplyJob).values(reply_parents)
        job_stmt = job_stmt.on_duplicate_key_update(
            parent_comment_id=job_stmt.inserted.parent_comment_id
        )
        db.execute(job_stmt)

    return new_count


def _refresh_video(db: Session, aweme_id: str) -> None:
    total = (
        db.scalar(select(func.count()).select_from(Comment).where(Comment.aweme_id == aweme_id))
        or 0
    )
    video = db.get(Video, aweme_id)
    if video is None:
        video = Video(aweme_id=aweme_id, comment_count=total)
        if settings.crawl_mock:
            video.desc = f"演示作品 · {aweme_id[-6:]}"
            video.author_name = "演示作者"
            video.digg_count = total * 13
        db.add(video)
    else:
        video.comment_count = total
    db.commit()


def _pending_reply_count(db: Session, task_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(ReplyJob)
            .where(
                ReplyJob.task_id == task_id,
                ReplyJob.status.in_(("pending", "running")),
            )
        )
        or 0
    )


def _finish_task(db: Session, task: Task) -> None:
    # 先结束当前事务，确保能读到其他线程/会话刚提交的回复任务状态
    db.commit()
    current_status = _task_status(db, task.id)
    if current_status is None:
        # 任务已被删除，无需更新状态
        return
    if current_status != TaskStatus.RUNNING.value:
        # 已暂停 / 冷却中：保持当前状态，恢复后继续采集
        return
    db.refresh(task)
    statuses = {shard.status for shard in task.shards}
    if ShardStatus.FAILED.value in statuses:
        task.status = TaskStatus.FAILED.value
        task.error = "至少一个分片采集失败，详见分片列表"
        db.commit()
        return
    if statuses != {ShardStatus.DONE.value}:
        db.commit()
        return

    pending_jobs = (
        db.scalar(
            select(func.count())
            .select_from(ReplyJob)
            .where(
                ReplyJob.task_id == task.id,
                ReplyJob.status.in_(("pending", "running")),
            )
        )
        or 0
    )
    failed_jobs = (
        db.scalar(
            select(func.count())
            .select_from(ReplyJob)
            .where(ReplyJob.task_id == task.id, ReplyJob.status == "failed")
        )
        or 0
    )
    if pending_jobs:
        task.status = TaskStatus.FAILED.value
        task.error = f"还有 {pending_jobs} 条评论的回复未抓取，可重新启动任务继续"
    else:
        task.status = TaskStatus.DONE.value
        if failed_jobs:
            task.error = f"有 {failed_jobs} 条评论的回复抓取失败，可重新启动任务补抓"
        else:
            limit_tip = next(
                (shard.error for shard in task.shards if shard.status == ShardStatus.DONE.value and shard.error),
                None,
            )
            if limit_tip:
                task.error = limit_tip
    db.commit()


def _fail_task(db: Session, task_id: int, message: str) -> None:
    task = db.get(Task, task_id)
    if task is None:
        return
    if task.status in (TaskStatus.COOLDOWN.value, TaskStatus.PAUSED.value):
        # 冷却/暂停状态由自动恢复或用户操作接管，不覆盖为失败
        return
    task.status = TaskStatus.FAILED.value
    task.error = message[:500]
    db.commit()
