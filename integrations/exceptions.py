class IntegrationError(Exception):
    """An external service could not complete a request."""


class RequestBudgetExhausted(IntegrationError):
    """The current run has no remaining outbound requests."""
