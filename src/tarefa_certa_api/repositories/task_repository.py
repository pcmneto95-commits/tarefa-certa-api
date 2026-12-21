from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.task import Task, TaskPriority, TaskStatus


class TaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(
        self,
        task_id: UUID,
        owner_id: UUID,
        *,
        include_deleted: bool = False,
    ) -> Task | None:
        stmt = select(Task).where(
            Task.id == task_id,
            Task.owner_id == owner_id,
        )
        if not include_deleted:
            stmt = stmt.where(Task.deleted_at.is_(None))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_owner(
        self,
        owner_id: UUID,
        *,
        status: TaskStatus | None = None,
        priority: TaskPriority | None = None,
        search: str | None = None,
        include_deleted: bool = False,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[Task], int]:
        # owner_id é sempre obrigatório, inclusive com include_deleted=True.
        filters: list[Any] = [Task.owner_id == owner_id]
        if not include_deleted:
            filters.append(Task.deleted_at.is_(None))
        if status is not None:
            filters.append(Task.status == status)
        if priority is not None:
            filters.append(Task.priority == priority)
        if search is not None and search.strip():
            pattern = f"%{search.strip()}%"
            filters.append(
                or_(
                    Task.title.ilike(pattern),
                    Task.description.ilike(pattern),
                )
            )

        count_stmt = select(func.count()).select_from(Task).where(*filters)
        total_result = await self.session.execute(count_stmt)
        total = int(total_result.scalar_one())

        offset = (page - 1) * size
        items_stmt = (
            select(Task)
            .where(*filters)
            .order_by(Task.created_at.desc(), Task.id.desc())
            .offset(offset)
            .limit(size)
        )
        items_result = await self.session.execute(items_stmt)
        items = list(items_result.scalars().all())
        return items, total

    async def create(
        self,
        *,
        owner_id: UUID,
        title: str,
        description: str | None,
        status: TaskStatus,
        priority: TaskPriority,
        due_date: datetime | None,
    ) -> Task:
        task = Task(
            owner_id=owner_id,
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_date=due_date,
        )
        self.session.add(task)
        await self.session.flush()
        await self.session.refresh(task)
        return task

    async def update_with_version(
        self,
        *,
        task_id: UUID,
        owner_id: UUID,
        expected_version: int,
        values: dict[str, Any],
    ) -> Task | None:
        update_values = {
            **values,
            "version": expected_version + 1,
            "updated_at": datetime.now(UTC),
        }
        stmt = (
            update(Task)
            .where(
                Task.id == task_id,
                Task.owner_id == owner_id,
                Task.deleted_at.is_(None),
                Task.version == expected_version,
            )
            .values(**update_values)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        if result.rowcount == 0:
            return None
        await self.session.flush()
        refresh_stmt = (
            select(Task)
            .where(
                Task.id == task_id,
                Task.owner_id == owner_id,
                Task.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
        refreshed = await self.session.execute(refresh_stmt)
        return refreshed.scalar_one_or_none()

    async def soft_delete(
        self,
        *,
        task_id: UUID,
        owner_id: UUID,
        deleted_at: datetime,
    ) -> bool:
        stmt = (
            update(Task)
            .where(
                Task.id == task_id,
                Task.owner_id == owner_id,
                Task.deleted_at.is_(None),
            )
            .values(
                deleted_at=deleted_at,
                updated_at=deleted_at,
                version=Task.version + 1,
            )
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        await self.session.flush()
        return result.rowcount > 0

    async def restore_with_version(
        self,
        *,
        task_id: UUID,
        owner_id: UUID,
        expected_version: int,
        now: datetime,
    ) -> Task | None:
        stmt = (
            update(Task)
            .where(
                Task.id == task_id,
                Task.owner_id == owner_id,
                Task.deleted_at.is_not(None),
                Task.version == expected_version,
            )
            .values(deleted_at=None, updated_at=now, version=expected_version + 1)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        if result.rowcount == 0:
            return None
        await self.session.flush()
        refresh_stmt = (
            select(Task)
            .where(Task.id == task_id, Task.owner_id == owner_id)
            .execution_options(populate_existing=True)
        )
        refreshed = await self.session.execute(refresh_stmt)
        return refreshed.scalar_one_or_none()

    async def restore(
        self,
        *,
        task: Task,
        now: datetime,
    ) -> Task:
        task.deleted_at = None
        task.updated_at = now
        task.version += 1
        await self.session.flush()
        await self.session.refresh(task)
        return task
