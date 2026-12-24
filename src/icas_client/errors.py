from __future__ import annotations


class IcasError(Exception):
    def __init__(self, status: int, payload: dict):
        self.status = status
        self.payload = payload
        super().__init__(f"ICAS {status}: {payload}")


class AuthError(IcasError):
    pass
