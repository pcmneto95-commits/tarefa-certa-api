from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.api.v1.dependencies import (
    get_ai_service,
    get_current_user,
    get_idempotency_key,
    get_request_id,
)
from tarefa_certa_api.core.config import Settings, get_settings
from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.core.exceptions import BadRequestError
from tarefa_certa_api.core.openapi import RESPONSE_401, RESPONSE_409
from tarefa_certa_api.core.rate_limit import shared_limit_route
from tarefa_certa_api.models.user import User
from tarefa_certa_api.schemas.ai import TrilhaAnalysisResponse
from tarefa_certa_api.schemas.common import PaginatedResponse
from tarefa_certa_api.schemas.trilha import (
    TrilhaCreate,
    TrilhaResponse,
    TrilhaRestoreRequest,
    TrilhaUpdate,
)
from tarefa_certa_api.services.ai_service import AiService, validate_image
from tarefa_certa_api.services.trilha_service import TrilhaService

router = APIRouter(prefix="/trilhas", tags=["Trilhas"], responses=RESPONSE_401)
AI_RATE_SCOPE = "ai"


def _ai_rate_limit(*_args: object) -> str:
    return get_settings().rate_limit_ai


@router.post(
    "/analyze-image",
    summary="Analisa objetivo e ementa; o print (imagem) é opcional",
    description=(
        "Recebe `multipart/form-data` com `objective` (obrigatório), `syllabus` "
        "(texto da ementa) e `image` (**opcional**: PNG, JPEG ou WebP). É "
        "possível analisar só com texto, sem imagem; é preciso enviar a imagem "
        "ou a ementa (senão 400). A imagem é processada em memória e nunca é "
        "gravada. Devolve um rascunho para revisão, sem persistir; o campo "
        "`ai_source` indica a origem da análise: `gemini` ou `fallback` (análise "
        "local offline, usada quando não há chave, ocorre timeout/erro ou a "
        "resposta é inválida)."
    ),
    response_model=TrilhaAnalysisResponse,
)
@shared_limit_route(_ai_rate_limit, scope=AI_RATE_SCOPE)
async def analyze_image(
    request: Request,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    objective: Annotated[str, Form(min_length=1, max_length=1000)],
    syllabus: Annotated[str, Form(max_length=20000)] = "",
    image: Annotated[UploadFile | None, File()] = None,
) -> TrilhaAnalysisResponse:
    del request, response, current_user
    payload = None
    if image is not None:
        # Lê no máximo limite+1 bytes, em memória; o arquivo nunca vai para disco.
        data = await image.read(settings.ai_max_image_bytes + 1)
        await image.close()
        if data:
            payload = validate_image(data, max_bytes=settings.ai_max_image_bytes)
    if payload is None and not syllabus.strip():
        raise BadRequestError("Envie uma imagem ou o texto da ementa para analisar.")
    return await ai_service.analyze(
        objective=objective.strip(), syllabus=syllabus, image=payload
    )


@router.post(
    "",
    summary="Cria uma trilha (IA automática sem focus/skip), com Idempotency-Key",
    status_code=status.HTTP_201_CREATED,
    response_model=TrilhaResponse,
    responses=RESPONSE_409,
)
@shared_limit_route(_ai_rate_limit, scope=AI_RATE_SCOPE)
async def create_trilha(
    request: Request,
    payload: TrilhaCreate,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
    request_id: Annotated[str, Depends(get_request_id)],
    idempotency_key: Annotated[str | None, Depends(get_idempotency_key)] = None,
) -> TrilhaResponse:
    del request
    service = TrilhaService(session=session, settings=settings, ai_service=ai_service)
    result = await service.create_trilha(
        owner_id=current_user.id,
        payload=payload,
        request_id=request_id,
        idempotency_key=idempotency_key,
    )
    response.status_code = result.status_code
    if result.replayed:
        response.headers["X-Idempotent-Replayed"] = "true"
    return result.trilha


@router.get(
    "",
    summary="Lista as trilhas do usuário autenticado (paginado)",
    description=(
        "Por padrão oculta trilhas removidas. Use `include_deleted=true` para "
        "incluir a lixeira; o filtro por dono continua obrigatório."
    ),
    response_model=PaginatedResponse[TrilhaResponse],
)
async def list_trilhas(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
    include_deleted: Annotated[
        bool,
        Query(description="Inclui trilhas na lixeira (soft delete). Só as suas."),
    ] = False,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[TrilhaResponse]:
    service = TrilhaService(session=session, settings=settings, ai_service=ai_service)
    return await service.list_trilhas(
        current_user.id, include_deleted=include_deleted, page=page, size=size
    )


@router.get(
    "/{trilha_id}",
    summary="Obtém uma trilha pelo ID",
    response_model=TrilhaResponse,
)
async def get_trilha(
    trilha_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
) -> TrilhaResponse:
    service = TrilhaService(session=session, settings=settings, ai_service=ai_service)
    return await service.get_trilha(current_user.id, trilha_id)


@router.patch(
    "/{trilha_id}",
    summary="Atualiza parcialmente uma trilha com Optimistic Locking",
    response_model=TrilhaResponse,
    responses=RESPONSE_409,
)
async def update_trilha(
    trilha_id: UUID,
    payload: TrilhaUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
) -> TrilhaResponse:
    service = TrilhaService(session=session, settings=settings, ai_service=ai_service)
    return await service.update_trilha(current_user.id, trilha_id, payload)


@router.delete(
    "/{trilha_id}",
    summary="Remove uma trilha (soft delete)",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_trilha(
    trilha_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
) -> Response:
    service = TrilhaService(session=session, settings=settings, ai_service=ai_service)
    await service.delete_trilha(current_user.id, trilha_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{trilha_id}/restore",
    summary="Restaura uma trilha removida (exige a versão atual)",
    response_model=TrilhaResponse,
    responses=RESPONSE_409,
)
async def restore_trilha(
    trilha_id: UUID,
    payload: TrilhaRestoreRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    ai_service: Annotated[AiService, Depends(get_ai_service)],
) -> TrilhaResponse:
    service = TrilhaService(session=session, settings=settings, ai_service=ai_service)
    return await service.restore_trilha(
        current_user.id, trilha_id, version=payload.version
    )
