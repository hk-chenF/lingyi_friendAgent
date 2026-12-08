"""v1 路由汇总。"""

from fastapi import APIRouter

from app.api.v1.endpoints import asr, auth, conversations, health, personas, proactive, tts

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(personas.router)
api_router.include_router(conversations.router)
api_router.include_router(proactive.router)
api_router.include_router(tts.router)
api_router.include_router(asr.router)
