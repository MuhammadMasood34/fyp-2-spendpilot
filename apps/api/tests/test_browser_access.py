"""The web app calls the API from another origin, so the browser asks first."""

from fastapi.testclient import TestClient

WEB = "http://localhost:3000"


def test_the_browser_may_use_every_method_the_api_has(api: TestClient) -> None:
    """A route whose method the browser may not use works in tests and fails on screen."""
    paths = api.get("/openapi.json").json()["paths"]
    methods = {method.upper() for operations in paths.values() for method in operations}
    assert methods, "no routes found"
    for method in sorted(methods):
        asked = api.options(
            "/v1/me",
            headers={
                "Origin": WEB,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "authorization,content-type,x-org-id",
            },
        )
        assert asked.status_code == 200, f"{method}: {asked.text}"
        assert asked.headers["access-control-allow-origin"] == WEB


def test_another_origin_is_not_allowed(api: TestClient) -> None:
    asked = api.options(
        "/v1/me",
        headers={"Origin": "https://elsewhere.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in asked.headers
