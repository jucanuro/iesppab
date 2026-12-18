from __future__ import annotations


class AssistantError(Exception):
    """Error controlado del asistente; su mensaje se muestra al usuario."""


class AssistantDisabledError(AssistantError):
    pass


class AssistantLimitError(AssistantError):
    pass


class AssistantFragmentError(AssistantError):
    pass


class AssistantProviderError(AssistantError):
    pass


class AssistantBusyError(AssistantProviderError):
    """El proveedor está saturado o sin cuota (429/500/503) o no respondió a tiempo."""
