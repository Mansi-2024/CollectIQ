from typing import Any


class CollectIQError(Exception):
    """Base application exception mapped to a consistent API error envelope."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "APPLICATION_ERROR",
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


class NotFoundError(CollectIQError):
    def __init__(self, message: str = "Resource not found", details: Any = None) -> None:
        super().__init__(message, code="NOT_FOUND", status_code=404, details=details)


class ConflictError(CollectIQError):
    def __init__(self, message: str = "Resource conflict", details: Any = None) -> None:
        super().__init__(message, code="CONFLICT", status_code=409, details=details)


class TenantAccessError(CollectIQError):
    def __init__(self, message: str = "Access denied for this organization") -> None:
        super().__init__(message, code="TENANT_ACCESS_DENIED", status_code=403)


class UnauthorizedError(CollectIQError):
    def __init__(self, message: str = "Unauthorized") -> None:
        super().__init__(message, code="UNAUTHORIZED", status_code=401)
