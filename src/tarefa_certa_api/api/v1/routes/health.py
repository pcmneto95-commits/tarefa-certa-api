from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.core.exceptions import ServiceUnavailableError
from tarefa_certa_api.schemas.common import HealthResponse

router = APIRouter(prefix="/health", tags=["Saúde"])


@router.get(
    "/live",
    summary="Liveness probe da API",
    response_model=HealthResponse,
)
async def liveness_check() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get(
    "/ready",
    summary="Readiness probe verificando conexão com o PostgreSQL",
    response_model=HealthResponse,
)
async def readiness_check(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> HealthResponse:
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        raise ServiceUnavailableError(
            "Banco de dados indisponível no momento."
        ) from exc
    return HealthResponse(status="ok", database="ok")
