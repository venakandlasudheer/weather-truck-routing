"""Domain errors that map cleanly onto HTTP responses."""


class ServiceError(Exception):
    status = 500
    code = "internal_error"


class ConfigError(ServiceError):
    status = 503
    code = "not_configured"


class UpstreamError(ServiceError):
    """A third-party API (Mapbox, Open-Meteo) failed or was unreachable."""

    status = 502
    code = "upstream_error"


class NoRouteError(ServiceError):
    status = 422
    code = "no_route"


class QuotaExceeded(UpstreamError):
    """An hourly/daily quota is used up, so retrying within seconds is pointless."""
