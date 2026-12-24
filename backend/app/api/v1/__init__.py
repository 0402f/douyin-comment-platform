from fastapi import APIRouter

from app.api.v1 import accounts, comments, stats, tasks, videos

api_router = APIRouter()
api_router.include_router(tasks.router)
api_router.include_router(accounts.router)
api_router.include_router(comments.router)
api_router.include_router(videos.router)
api_router.include_router(stats.router)
