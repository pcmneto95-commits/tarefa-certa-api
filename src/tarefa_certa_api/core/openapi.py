"""Respostas de erro documentadas no OpenAPI (RFC 7807, application/problem+json)."""

from typing import Any

from pydantic import BaseModel, Field

from tarefa_certa_api.core.exceptions import PROBLEM_MEDIA_TYPE


class ProblemDetails(BaseModel):
    """Corpo de erro devolvido por `build_problem_response` (só documentação)."""

    type: str
    title: str
    status: int
    detail: str
    instance: str = Field(description="Caminho da requisição.")
    request_id: str | None = None
    errors: list[dict[str, Any]] | None = Field(
        default=None,
        description="Presente apenas em erros de validação (422).",
    )


_DESCRIPTIONS: dict[int, str] = {
    401: (
        "Não autenticado: credenciais inválidas ou token ausente, inválido ou expirado."
    ),
    409: (
        "Conflito: recurso já existente, estado incompatível ou "
        "versão desatualizada (Optimistic Locking)."
    ),
}

_EXAMPLES: dict[int, dict[str, Any]] = {
    401: {
        "type": "urn:tarefa-certa:error:unauthorized",
        "title": "Não autenticado",
        "status": 401,
        "detail": "Token expirado.",
        "instance": "/api/v1/tasks",
        "request_id": "00000000-0000-0000-0000-000000000000",
    },
    409: {
        "type": "urn:tarefa-certa:error:optimistic-lock",
        "title": "Conflito de concorrência otimista",
        "status": 409,
        "detail": "Conflito de versão: esperado 2, recebido 1.",
        "instance": "/api/v1/tasks/{task_id}/restore",
        "request_id": "00000000-0000-0000-0000-000000000000",
    },
}


def problem_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    """Monta `responses=` com `application/problem+json` para os códigos."""
    base_schema = ProblemDetails.model_json_schema()
    return {
        code: {
            "description": _DESCRIPTIONS[code],
            "content": {
                PROBLEM_MEDIA_TYPE: {
                    "schema": dict(base_schema),
                    "example": _EXAMPLES[code],
                }
            },
        }
        for code in codes
    }


RESPONSE_401 = problem_responses(401)
RESPONSE_409 = problem_responses(409)
