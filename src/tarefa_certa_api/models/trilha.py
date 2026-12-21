from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from tarefa_certa_api.core.database import Base, UTCDateTime, enum_in_check


class AiSource(StrEnum):
    GEMINI = "gemini"
    FALLBACK = "fallback"
    MANUAL = "manual"


def _enum_values(enum_cls: type[StrEnum]) -> list[str]:
    return [item.value for item in enum_cls]


class Trilha(Base):
    __tablename__ = "trilhas"
    __table_args__ = (
        CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 100",
            name="ck_trilhas_relevance_score_range",
        ),
        CheckConstraint(
            enum_in_check("ai_source", AiSource), name="ck_trilhas_ai_source"
        ),
        CheckConstraint("version >= 1", name="ck_trilhas_version_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    syllabus: Mapped[str] = mapped_column(Text, nullable=False, default="")
    focus_items: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    skip_items: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    relevance_score: Mapped[int] = mapped_column(Integer, nullable=False)
    ai_source: Mapped[AiSource] = mapped_column(
        SAEnum(
            AiSource,
            native_enum=False,
            values_callable=_enum_values,
            length=16,
        ),
        default=AiSource.MANUAL,
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
