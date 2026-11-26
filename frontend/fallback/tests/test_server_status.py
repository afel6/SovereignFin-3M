"""Page tests for the sidebar line that says which server answers."""

import httpx
from streamlit.testing.v1 import AppTest

from frontend.fallback.tests.conftest import (
    MOCK_TITLE,
    FakeApi,
    raising,
    respond,
)
from frontend.fallback.tests.test_app import has_badge, started, texts


def test_mock_title_shows_the_mock_badge(app: AppTest, fake_api: FakeApi):
    """Catches a page that hides the mock-server warning."""
    fake_api.openapi = respond(body={"info": {"title": MOCK_TITLE}})
    started(app)
    assert has_badge(app, "Mock server: canned answers")
    assert not any(t.startswith("Server") for t in texts(app))


def test_live_title_shows_the_live_line(app: AppTest, fake_api: FakeApi):
    """Catches a live server shown as mock or not named."""
    started(app)
    assert "Server: SovereignFin-3M API" in texts(app)
    assert not has_badge(app, "Mock server")


def test_unidentified_server_shows_the_neutral_line(app: AppTest, fake_api: FakeApi):
    """Catches a failed openapi lookup shown as live or mock."""
    fake_api.openapi = respond(404, {"detail": "Not Found"})
    started(app)
    assert "Server type not identified" in texts(app)
    assert not has_badge(app, "Mock server")


def test_failed_health_shows_no_server_line(app: AppTest, fake_api: FakeApi):
    """Catches a server line next to the 'Status unknown' failure."""
    fake_api.health = raising(httpx.ConnectError("down"))
    fake_api.openapi = respond(body={"info": {"title": MOCK_TITLE}})
    started(app)
    assert has_badge(app, "Status unknown")
    assert not any(t.startswith("Server") for t in texts(app))
    assert not has_badge(app, "Mock server")


def test_openapi_fetched_once_and_refresh_fetches_both_again(app: AppTest, fake_api: FakeApi):
    """Catches a refetch on every rerun or a refresh that updates only one of the two."""
    started(app)
    app.run()
    assert fake_api.openapi_calls() == 1
    assert fake_api.health_calls() == 1
    app.button(key="refresh_health").click()
    app.run()
    assert not app.exception
    assert fake_api.openapi_calls() == 2
    assert fake_api.health_calls() == 2
