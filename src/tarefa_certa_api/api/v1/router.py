from fastapi import APIRouter

from tarefa_certa_api.api.v1.routes import auth, health, logs, tasks, trilhas

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(trilhas.router)
api_v1_router.include_router(logs.router)
api_v1_router.include_router(health.router, include_in_schema=False)
