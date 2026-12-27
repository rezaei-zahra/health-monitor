import pytest

from app.services.routes import allowed_methods

ID = "3f2b8c1e-5d4a-4f6b-9a7c-1e2d3c4b5a69"


@pytest.mark.parametrize(
    ("path", "methods"),
    [
        ("targets", {"GET", "POST"}),
        (f"targets/{ID}", {"GET", "PATCH", "DELETE"}),
        (f"targets/{ID}/status", {"GET"}),
        (f"targets/{ID}/results", {"GET"}),
        ("summary", {"GET"}),
        ("incidents", {"GET"}),
    ],
)
def test_the_published_routes(path, methods):
    assert allowed_methods(path) == methods


@pytest.mark.parametrize(
    "path",
    [
        "",
        "healthz",
        "readyz",
        "metrics",
        "targets/",
        "targets/not-a-uuid",
        f"targets/{ID}/",
        f"targets/{ID}/secret",
        f"targets/{ID}/status/more",
        f"targets/{ID.upper()}/status",
        "targets/../healthz",
        "targets/%2e%2e/healthz",
        f"targets/{ID}%0a",
        "summary/",
        "incidents?x=1",
        "../targets",
        "//targets",
    ],
)
def test_everything_else_is_unknown(path):
    assert allowed_methods(path) is None
