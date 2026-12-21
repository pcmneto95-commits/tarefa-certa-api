from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from tarefa_certa_api.models.access_log import AccessAction


class AccessLogResponse(BaseModel):
    """Exposição mínima: nada além do necessário para o painel de auditoria."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action: AccessAction
    request_id: str
    created_at: datetime
