"""Limite de tamanho do corpo para uploads, aplicado ANTES do parser multipart.

Sem isso, o Starlette gravaria em arquivo temporário (disco) as partes acima do
`spool_max_size`. Com o corpo limitado e `spool_max_size` ajustado acima desse
limite (ver `create_app`), o print fica só em memória.
"""

import json
from typing import Any, cast

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PROBLEM_MEDIA_TYPE = "application/problem+json"


class _BodyTooLargeError(BaseException):
    """Sinal interno. Herda de BaseException de propósito: o FastAPI converte
    qualquer `Exception` lançada durante o parse do corpo em 400 e esconderia o 413.
    Nunca escapa deste módulo (capturado em `BodySizeLimitMiddleware.__call__`).
    """


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, *, path_suffix: str, max_bytes: int) -> None:
        self.app = app
        self.path_suffix = path_suffix
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not str(scope["path"]).endswith(self.path_suffix)
        ):
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length")
        if (
            declared is not None
            and declared.isdigit()
            and int(declared) > self.max_bytes
        ):
            await self._reject(scope, send)
            return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLargeError
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLargeError:
            if response_started:
                raise
            await self._reject(scope, send)

    async def _reject(self, scope: Scope, send: Send) -> None:
        state = cast(dict[str, Any], scope.get("state") or {})
        body = json.dumps(
            {
                "type": "urn:tarefa-certa:error:payload-too-large",
                "title": "Conteúdo grande demais",
                "status": 413,
                "detail": "O corpo da requisição excede o tamanho máximo permitido.",
                "instance": str(scope["path"]),
                "request_id": state.get("request_id"),
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", PROBLEM_MEDIA_TYPE.encode()),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
