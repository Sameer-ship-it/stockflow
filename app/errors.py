"""Business exceptions mapped to safe API responses."""


class DomainError(Exception):
    """Base domain exception."""


StockFlowError = DomainError


class NotFoundError(DomainError):
    """Requested resource was not found."""


class ConflictError(DomainError):
    """Requested change conflicts with the current resource state."""


class InsufficientStockError(ConflictError):
    """A sale would make on-hand inventory negative."""


class ImportParseError(DomainError):
    """An import source cannot be decoded or has an unsupported structure."""
