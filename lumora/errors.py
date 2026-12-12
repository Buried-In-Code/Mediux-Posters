__all__ = ["AuthenticationError", "MediuxError", "ServiceError"]


class ServiceError(Exception): ...


class MediuxError(ServiceError):
    def __init__(self, status: int, code: str | None, message: str) -> None:
        self.status = status
        self.code = code
        super().__init__(message)


class AuthenticationError(ServiceError): ...
