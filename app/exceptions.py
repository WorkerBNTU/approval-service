class ServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class NotFoundError(ServiceError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, status_code=404)


class ConflictError(ServiceError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class IdempotencyConflictError(ServiceError):
    def __init__(self, message: str = "Idempotency key reused with different payload") -> None:
        super().__init__(message, status_code=409)
