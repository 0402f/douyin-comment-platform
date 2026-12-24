import time
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

import app.models  # noqa: F401  确保所有模型注册到元数据
from app.api.v1 import api_router
from app.core.config import settings
from app.core.database import Base, engine


def _create_tables(retries: int = 5, delay: float = 2.0) -> None:
    """等待数据库就绪后建表，容器首次启动时数据库往往还没起来。"""
    for attempt in range(1, retries + 1):
        try:
            Base.metadata.create_all(bind=engine)
            _ensure_columns()
            return
        except OperationalError:
            if attempt == retries:
                raise
            time.sleep(delay)


def _ensure_columns() -> None:
    """轻量升级旧库：为已存在的表补齐新增字段，避免手动迁移。"""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("tasks")}
    if "fetch_replies" not in columns:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE tasks ADD COLUMN fetch_replies TINYINT(1) NOT NULL DEFAULT 1"
                )
            )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    _create_tables()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/health", tags=["system"])
def health() -> dict:
    return {"status": "ok", "mock": settings.crawl_mock}
