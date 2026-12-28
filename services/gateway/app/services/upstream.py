"""The only code that talks to health-service; it decides what crosses the boundary."""

from dataclasses import dataclass

import httpx

# Request headers that are passed on. Everything else (Authorization above all) stays here.
FORWARDED_REQUEST_HEADERS = ("content-type", "accept")


class UpstreamError(Exception):
    """health-service could not give an answer."""


class UpstreamTimeoutError(UpstreamError):
    pass


class UpstreamUnavailableError(UpstreamError):
    pass


@dataclass(frozen=True)
class UpstreamResponse:
    status: int
    body: bytes
    content_type: str | None


class Upstream:
    def __init__(
        self,
        base_url: str,
        timeout: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        # One client for the life of the process: it keeps connections open and reuses them.
        # follow_redirects=False: a redirect from upstream is an answer, not an instruction.
        # trust_env=False: ignore environment proxy settings and connect directly.
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            trust_env=False,
        )

    def forward(
        self,
        method: str,
        path: str,
        *,
        query: bytes,
        body: bytes,
        headers: dict[str, str],
        request_id: str | None = None,
    ) -> UpstreamResponse:
        sent = {k: v for k, v in headers.items() if k.lower() in FORWARDED_REQUEST_HEADERS}

        if request_id:
            sent["X-Request-ID"] = request_id

        url = httpx.URL(f"/{path}").copy_with(query=query or None)

        try:
            response = self._client.request(
                method,
                url,
                content=body or None,
                headers=sent,
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeoutError(str(exc)) from exc
        except httpx.TransportError as exc:
            raise UpstreamUnavailableError(str(exc)) from exc

        return UpstreamResponse(
            status=response.status_code,
            body=response.content,
            content_type=response.headers.get("content-type"),
        )

    def is_ready(self) -> bool:
        try:
            return self._client.get("/healthz").status_code == 200
        except httpx.HTTPError:
            return False
