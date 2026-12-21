"""Add refresh_tokens, trilhas, access_logs and CHECK constraints on tasks.

Revision ID: 0002_refresh_trilhas_logs
Revises: 0001_initial_schema
Create Date: 2026-12-20 01:30:00.000000

Notes:
- The three new tables are created empty, so there is no lock risk.
- The CHECKs on `tasks` validate existing rows. If any row violates them the
  migration fails and (PostgreSQL has transactional DDL) rolls back untouched.
  On a large `tasks` table, prefer `ADD CONSTRAINT ... NOT VALID` followed by
  `VALIDATE CONSTRAINT` in a separate step.
- Fully reversible: `downgrade` drops the CHECKs and the three tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_refresh_trilhas_logs"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- CHECK constraints on the existing table (item 5 of the diagnosis) ---
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.create_check_constraint(
            "ck_tasks_status",
            "status IN ('pendente', 'em_andamento', 'concluida')",
        )
        batch_op.create_check_constraint(
            "ck_tasks_priority",
            "priority IN ('baixa', 'media', 'alta')",
        )
        batch_op.create_check_constraint("ck_tasks_version_positive", "version >= 1")

    # --- refresh_tokens ---
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("jti", sa.String(length=36), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "expires_at > created_at", name="ck_refresh_tokens_expires_after_created"
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_refresh_tokens_jti"), "refresh_tokens", ["jti"], unique=True
    )
    op.create_index(
        op.f("ix_refresh_tokens_owner_id"), "refresh_tokens", ["owner_id"], unique=False
    )

    # --- trilhas ---
    op.create_table(
        "trilhas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("syllabus", sa.Text(), nullable=False),
        sa.Column("focus_items", sa.JSON(), nullable=False),
        sa.Column("skip_items", sa.JSON(), nullable=False),
        sa.Column("relevance_score", sa.Integer(), nullable=False),
        sa.Column(
            "ai_source",
            sa.Enum(
                "gemini",
                "fallback",
                "manual",
                name="aisource",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 100",
            name="ck_trilhas_relevance_score_range",
        ),
        sa.CheckConstraint(
            "ai_source IN ('gemini', 'fallback', 'manual')",
            name="ck_trilhas_ai_source",
        ),
        sa.CheckConstraint("version >= 1", name="ck_trilhas_version_positive"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_trilhas_owner_id"), "trilhas", ["owner_id"], unique=False)

    # --- access_logs (append-only) ---
    op.create_table(
        "access_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column(
            "action",
            sa.Enum(
                "login",
                "logout",
                "refresh",
                "refresh_reuse_detected",
                "task_created",
                "trilha_created",
                name="accessaction",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('login', 'logout', 'refresh', 'refresh_reuse_detected', "
            "'task_created', 'trilha_created')",
            name="ck_access_logs_action",
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_access_logs_owner_created",
        "access_logs",
        ["owner_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_access_logs_owner_created", table_name="access_logs")
    op.drop_table("access_logs")

    op.drop_index(op.f("ix_trilhas_owner_id"), table_name="trilhas")
    op.drop_table("trilhas")

    op.drop_index(op.f("ix_refresh_tokens_owner_id"), table_name="refresh_tokens")
    op.drop_index(op.f("ix_refresh_tokens_jti"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")

    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_constraint("ck_tasks_version_positive", type_="check")
        batch_op.drop_constraint("ck_tasks_priority", type_="check")
        batch_op.drop_constraint("ck_tasks_status", type_="check")
