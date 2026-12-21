from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

TopicText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class AiAnalysisOutput(BaseModel):
    """Contrato validado da saída da IA (Gemini ou fallback local).

    Qualquer resposta fora deste schema é descartada e vira fallback.
    """

    focus_items: list[TopicText] = Field(min_length=1, max_length=10)
    skip_items: list[TopicText] = Field(default_factory=list, max_length=10)
    relevance_score: int = Field(ge=0, le=100)
    summary: str = Field(default="", max_length=600)
    extracted_text: str | None = Field(default=None, max_length=4000)


class TrilhaAnalysisResponse(AiAnalysisOutput):
    ai_source: Literal["gemini", "fallback"]
