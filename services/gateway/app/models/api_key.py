from dataclasses import dataclass


@dataclass(frozen=True)
class ApiKey:
    """A client that may use the gateway.

    We never store the key itself, only its SHA-256 digest: whoever reads the configuration
    (a repository, a log, a screenshot) cannot use the digest to call the API.
    """

    name: str
    digest: str  # 64 lower-case hex characters
