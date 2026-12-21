from collections.abc import Awaitable, Callable
from typing import Protocol, cast

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)


class _LimiterProtocol(Protocol):
    def limit(
        self,
        limit_value: str | Callable[..., str],
    ) -> Callable[[Callable[..., object]], Callable[..., object]]: ...

    def shared_limit(
        self,
        limit_value: str | Callable[..., str],
        scope: str,
        key_func: Callable[..., str] | None = None,
    ) -> Callable[[Callable[..., object]], Callable[..., object]]: ...


def limit_route[**P, R](
    limit_value: str | Callable[..., str],
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    def decorator(
        func: Callable[P, Awaitable[R]],
    ) -> Callable[P, Awaitable[R]]:
        typed_limiter = cast(_LimiterProtocol, limiter)
        raw_decorator = typed_limiter.limit(limit_value)
        return cast(Callable[P, Awaitable[R]], raw_decorator(func))

    return decorator


def user_or_ip_key(request: Request) -> str:
    """Chave por usuário autenticado (definida em get_current_user); senão, por IP."""
    user_id = getattr(request.state, "user_id", None)
    if user_id is not None:
        return f"user:{user_id}"
    return get_remote_address(request)


def shared_limit_route[**P, R](
    limit_value: str | Callable[..., str],
    *,
    scope: str,
    key_func: Callable[..., str] = user_or_ip_key,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Limite com contador COMPARTILHADO entre as rotas que usam o mesmo `scope`."""

    def decorator(
        func: Callable[P, Awaitable[R]],
    ) -> Callable[P, Awaitable[R]]:
        typed_limiter = cast(_LimiterProtocol, limiter)
        raw_decorator = typed_limiter.shared_limit(
            limit_value, scope=scope, key_func=key_func
        )
        return cast(Callable[P, Awaitable[R]], raw_decorator(func))

    return decorator
