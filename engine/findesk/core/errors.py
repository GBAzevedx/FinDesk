"""Erros de domínio com códigos estáveis.

Os códigos são consumidos pela interface para exibir mensagens compreensíveis.
Mensagens aqui são em português e nunca contêm stack traces, conteúdo integral
de documentos ou caminhos pessoais completos.
"""

from __future__ import annotations

from typing import Any


class FinDeskError(Exception):
    """Erro esperado e tratável, com código estável e mensagem amigável."""

    code: str = "internal_error"

    def __init__(self, message: str, *, code: str | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class ValidationError(FinDeskError):
    code = "validation_error"


class FileAccessError(FinDeskError):
    code = "file_access_error"


class UnsupportedFileError(FinDeskError):
    code = "unsupported_file"


class LimitExceededError(FinDeskError):
    code = "limit_exceeded"


class NotFoundError(FinDeskError):
    code = "not_found"


class ConflictError(FinDeskError):
    code = "conflict"


class CancelledError(FinDeskError):
    code = "cancelled"

    def __init__(self, message: str = "Operação cancelada pelo usuário."):
        super().__init__(message)


class AIError(FinDeskError):
    """Falha do assistente local (Ollama). O restante do FinDesk continua funcionando."""

    code = "ai_error"
