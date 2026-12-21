import asyncio
from typing import Any

import pytest
import structlog
from google.genai import errors as genai_errors

from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.core.exceptions import (
    BadRequestError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
)
from tarefa_certa_api.services import ai_service as ai_module
from tarefa_certa_api.services.ai_service import (
    AiService,
    GoogleGenaiTransport,
    ImagePayload,
    detect_image_mime,
    validate_image,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32

VALID_JSON = (
    '{"focus_items":["Redes","Linux"],"skip_items":["Historia"],'
    '"relevance_score":82,"summary":"Boa aderência.","extracted_text":null}'
)
SECRET_SYLLABUS = "TOPICO-ULTRASSECRETO-DA-EMENTA"
SECRET_KEY = "AIza-chave-que-nunca-pode-vazar"


class FakeTransport:
    def __init__(
        self,
        response: str | None = VALID_JSON,
        exc: BaseException | None = None,
        delay: float = 0.0,
    ) -> None:
        self.response = response
        self.exc = exc
        self.delay = delay
        self.calls: list[dict[str, Any]] = []

    async def generate_json(self, **kwargs: Any) -> str | None:
        self.calls.append(kwargs)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc is not None:
            raise self.exc
        return self.response


def _service(settings: Settings, transport: FakeTransport | None) -> AiService:
    return AiService(settings=settings, transport=transport)


async def test_sucesso_usa_gemini_e_valida_saida(test_settings: Settings) -> None:
    transport = FakeTransport()
    image = ImagePayload(data=PNG, mime_type="image/png")

    result = await _service(test_settings, transport).analyze(
        objective="Ser analista de SOC", syllabus="Redes\nLinux", image=image
    )

    assert result.ai_source == "gemini"
    assert result.focus_items == ["Redes", "Linux"]
    assert result.relevance_score == 82
    call = transport.calls[0]
    assert call["model"] == test_settings.gemini_model
    assert call["image"] == image
    assert "<objetivo>" in call["prompt"]


async def test_sem_chave_cai_no_fallback_local(test_settings: Settings) -> None:
    result = await _service(test_settings, None).analyze(
        objective="Trabalhar com redes e Linux",
        syllabus="- Redes TCP/IP\n- Linux básico\n- Culinária\n- Jardinagem",
    )

    assert result.ai_source == "fallback"
    assert 0 <= result.relevance_score <= 100
    assert "Redes TCP/IP" in result.focus_items
    assert "Culinária" in result.skip_items


@pytest.mark.parametrize(
    ("transport", "reason"),
    [
        (FakeTransport(exc=TimeoutError()), "timeout"),
        (
            FakeTransport(
                exc=genai_errors.ClientError(429, {"error": {"message": "quota"}})
            ),
            "quota_exceeded",
        ),
        (
            FakeTransport(
                exc=genai_errors.ServerError(503, {"error": {"message": "down"}})
            ),
            "api_error",
        ),
        (FakeTransport(exc=ConnectionError("rede caiu")), "network_error"),
        (FakeTransport(exc=RuntimeError("boom")), "unexpected_error"),
        (FakeTransport(response="isto não é json"), "invalid_output"),
        (FakeTransport(response='{"focus_items":["a"]}'), "invalid_output"),
        (
            FakeTransport(
                response=VALID_JSON.replace(
                    '"relevance_score":82', '"relevance_score":150'
                )
            ),
            "invalid_output",
        ),
        (
            FakeTransport(
                response=VALID_JSON.replace(
                    '"focus_items":["Redes","Linux"]', '"focus_items":[]'
                )
            ),
            "invalid_output",
        ),
        (FakeTransport(response=None), "empty_response"),
        (FakeTransport(response="   "), "empty_response"),
    ],
)
async def test_falhas_caem_no_fallback_sem_erro(
    test_settings: Settings, transport: FakeTransport, reason: str
) -> None:
    with structlog.testing.capture_logs() as logs:
        result = await _service(test_settings, transport).analyze(
            objective="Aprender Python", syllabus="Variáveis\nFunções\nClasses"
        )

    assert result.ai_source == "fallback"
    event = next(e for e in logs if e["event"] == "ai_analysis")
    assert event["source"] == "fallback"
    assert event["reason"] == reason
    assert event["duration_ms"] >= 0


async def test_timeout_real_do_transporte_vira_fallback(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_module, "_TIMEOUT_GRACE_SECONDS", 0.0)
    settings = test_settings.model_copy(update={"gemini_timeout_seconds": 0.05})

    result = await _service(settings, FakeTransport(delay=1.0)).analyze(
        objective="Aprender Python", syllabus="a\nb\nc"
    )

    assert result.ai_source == "fallback"


async def test_logs_nao_vazam_chave_texto_nem_bytes(test_settings: Settings) -> None:
    settings = test_settings.model_copy(update={"gemini_api_key": SECRET_KEY})
    failing = FakeTransport(
        exc=RuntimeError(f"erro com {SECRET_KEY} e {SECRET_SYLLABUS}")
    )
    image = ImagePayload(data=PNG, mime_type="image/png")

    with structlog.testing.capture_logs() as logs:
        await _service(settings, failing).analyze(
            objective="Objetivo secreto", syllabus=SECRET_SYLLABUS, image=image
        )
        await _service(settings, FakeTransport()).analyze(
            objective="Objetivo secreto", syllabus=SECRET_SYLLABUS
        )

    dump = repr(logs)
    assert logs
    for forbidden in (SECRET_KEY, SECRET_SYLLABUS, "Objetivo secreto", "PNG"):
        assert forbidden not in dump


async def test_transporte_google_envia_json_estruturado_e_imagem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class _Models:
        async def generate_content(self, **kwargs: Any) -> Any:
            captured.update(kwargs)

            class _Resp:
                text = VALID_JSON

            return _Resp()

    class _Aio:
        models = _Models()

    class _Client:
        def __init__(self, **kwargs: Any) -> None:
            captured["client_kwargs"] = kwargs
            self.aio = _Aio()

    monkeypatch.setattr(ai_module.genai, "Client", _Client)

    transport = GoogleGenaiTransport(api_key="k", timeout_seconds=7)
    text = await transport.generate_json(
        model="modelo-x",
        system_instruction="sys",
        prompt="oi",
        image=ImagePayload(data=PNG, mime_type="image/png"),
    )

    assert text == VALID_JSON
    assert captured["model"] == "modelo-x"
    assert captured["config"].response_mime_type == "application/json"
    assert captured["client_kwargs"]["http_options"].timeout == 7000
    assert len(captured["contents"][0].parts) == 2


@pytest.mark.parametrize(
    ("data", "mime"),
    [(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")],
)
def test_validate_image_aceita_formatos_reais(data: bytes, mime: str) -> None:
    assert detect_image_mime(data) == mime
    assert validate_image(data, max_bytes=1024).mime_type == mime


def test_validate_image_rejeita_tipo_tamanho_e_vazio() -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        validate_image(GIF, max_bytes=1024)
    with pytest.raises(UnsupportedMediaTypeError):
        validate_image(b"%PDF-1.7 ... .png", max_bytes=1024)
    with pytest.raises(PayloadTooLargeError):
        validate_image(PNG + b"\x00" * 2000, max_bytes=1024)
    with pytest.raises(BadRequestError):
        validate_image(b"", max_bytes=1024)
