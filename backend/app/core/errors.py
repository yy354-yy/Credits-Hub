"""Problem-details errors (application/problem+json)."""
from __future__ import annotations


class ApiError(Exception):
    """An error that maps to a stable code, HTTP status and problem document."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.headers = headers or {}


class ConfigError(RuntimeError):
    """Raised at startup when configuration (for example the key file) is bad."""


class CredentialError(RuntimeError):
    """Raised when ciphertext cannot be bound to the expected account."""


class UnsupportedOperation(RuntimeError):
    """A live platform adapter has no verified implementation in v1."""


def not_found(message: str = "资源不存在") -> ApiError:
    return ApiError("NOT_FOUND", message, 404)


def auth_required(message: str = "需要登录") -> ApiError:
    return ApiError("AUTH_REQUIRED", message, 401)


def csrf_invalid(message: str = "CSRF 校验失败") -> ApiError:
    return ApiError("CSRF_INVALID", message, 403)


def validation_error(message: str = "请求参数不合法") -> ApiError:
    return ApiError("VALIDATION_ERROR", message, 422)


def forbidden(message: str = "无权执行该操作") -> ApiError:
    return ApiError("FORBIDDEN", message, 403)


def conflict(message: str = "状态冲突") -> ApiError:
    return ApiError("CONFLICT", message, 409)
