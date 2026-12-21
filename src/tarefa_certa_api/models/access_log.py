from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Uuid
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from tarefa_certa_api.core.database import Base, UTCDateTime, enum_in_check


class AccessAction(StrEnum):
    LOGIN = "login"
    LOGOUT = "logout"
    REFRESH = "refresh"
    REFRESH_REUSE_DETECTED = "refresh_reuse_detected"
    TASK_CREATED = "task_created"
    TRILHA_CREATED = "trilha_created"


def _enum_values(enum_cls: type[StrEnum]) -> list[str]:
    return [item.value for item in enum_cls]


class AccessLog(Base):
    """Trilha de auditoria append-only.

    Guarda apenas quem (`owner_id`), o quê (`action`), quando e a correlação
    (`request_id`). Nunca senha, token, e-mail ou IP. Não há `updated_at`: o
    repositório só expõe inserção.
    """

    __tablename__ = "access_logs"
    __table_args__ = (
        Index("ix_access_logs_owner_created", "owner_id", "created_at"),
        CheckConstraint(
            enum_in_check("action", AccessAction), name="ck_access_logs_action"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[AccessAction] = mapped_column(
        SAEnum(
            AccessAction,
            native_enum=False,
            values_callable=_enum_values,
            length=32,
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
