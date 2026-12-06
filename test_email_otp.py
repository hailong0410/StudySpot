"""Exercise the email login flows with an isolated database and a fake delivery service."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import sqlite3
from urllib.error import HTTPError, URLError

import pytest

import app
from email_otp import LOGIN_SESSION_SECONDS, NoRedirects, OTPUnavailable, SupabaseEmailOTP, configured_otp
from test_app import token

pytestmark = pytest.mark.integration

CODE = "314159"
ALICE = "alice@vanderbilt.edu"
BOB = "bob@vanderbilt.edu"


class Mailbox:
    def __init__(self):
        self.pending = {}
        self.deliveries = []
        self.available = True

    def send(self, email):
        if not self.available:
            raise OTPUnavailable
        self.pending[email] = CODE
        self.deliveries.append(email)
        return True

    def verify(self, email, code):
        if not self.available:
            raise OTPUnavailable
        if self.pending.get(email) != code:
            return None
        del self.pending[email]
        return email


@pytest.fixture
def clock(monkeypatch):
    current = [datetime(2026, 12, 5, tzinfo=timezone.utc)]
    monkeypatch.setattr(app, "utc_now", lambda: current[0])
    return current


@pytest.fixture
def sign_in_app(tmp_path, clock):
    mailbox = Mailbox()
    web = app.create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "reports.sqlite3"),
        "DATASET": "campus",
        "SECRET_KEY": "test-only-key",
        "TEST_EMAIL_OTP": mailbox,
    })
    return web, mailbox


def request_code(client, email):
    return client.post("/spaces/1/sign-in", data={"csrf_token": token(client), "email": email})


def verify_code(client, email, code=CODE):
    return client.post("/spaces/1/sign-in/verify", data={
        "csrf_token": token(client), "email": email, "code": code,
    })


def report(client, space_id=1):
    return client.post(f"/spaces/{space_id}/reports", data={
        "csrf_token": token(client), "crowd": "medium", "noise": "quiet",
    })


def sign_in(client, email):
    assert request_code(client, email).status_code == 200
    assert verify_code(client, email).location == "/spaces/1#report"


def test_public_catalog_and_private_submission(sign_in_app, clock):
    web, mailbox = sign_in_app
    browser = web.test_client()
    assert browser.get("/").data.count(b'class="space"') == 8
    assert b"Sign in with Vanderbilt email" in browser.get("/spaces/1").data
    result = report(browser)
    assert result.status_code == 303 and result.location == "/spaces/1/sign-in"
    assert browser.get(result.location).headers["Cache-Control"] == "no-store"

    response = request_code(browser, "  ALICE@VANDERBILT.EDU ")
    assert response.status_code == 200 and mailbox.deliveries == [ALICE]
    assert ALICE.encode() in response.data and CODE.encode() not in response.data
    assert verify_code(browser, ALICE, "999999").status_code == 400
    assert verify_code(browser, ALICE).status_code == 303
    assert verify_code(web.test_client(), ALICE).status_code == 400

    assert report(browser).location == "/spaces/1#latest"
    view = web.test_client()
    for path in ("/", "/spaces/1", "/spaces/1/live", "/spaces/statuses"):
        assert ALICE.encode() not in view.get(path).data
    assert b"Somewhat busy" in view.get("/spaces/1/live").data
    clock[0] += timedelta(seconds=LOGIN_SESSION_SECONDS)
    assert report(browser).location == "/spaces/1/sign-in"


def test_cooldowns_are_per_verified_account_and_space(sign_in_app, clock):
    web, _ = sign_in_app
    alice, bob = web.test_client(), web.test_client()
    sign_in(alice, ALICE)
    sign_in(bob, BOB)
    assert report(alice).status_code == report(bob).status_code == 303
    blocked = report(alice)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "60"
    assert b"You recently reported on this space." in blocked.data
    assert b'<option value="medium" selected>' in blocked.data
    assert report(alice, 2).status_code == 303
    clock[0] += timedelta(seconds=60)
    assert report(alice).status_code == 303
    with sqlite3.connect(web.config["DATABASE"]) as db:
        assert db.execute("SELECT count(*) FROM status_reports").fetchone()[0] == 4
        assert ALICE not in "\n".join(db.iterdump())
        assert BOB not in "\n".join(db.iterdump())


def test_logout_revokes_the_server_session(sign_in_app):
    web, _ = sign_in_app
    browser, old_cookie_browser = web.test_client(), web.test_client()
    sign_in(browser, ALICE)
    csrf = token(browser)
    old_cookie_browser.set_cookie("session", browser.get_cookie("session").value)
    assert browser.post("/spaces/1/sign-out").status_code == 400
    assert browser.post("/spaces/1/sign-out", data={"csrf_token": csrf}).status_code == 303
    assert report(browser).location == "/spaces/1/sign-in"
    assert report(old_cookie_browser).location == "/spaces/1/sign-in"


def test_form_rejects_wrong_domains_and_limits_code_attempts(sign_in_app, clock):
    web, mailbox = sign_in_app
    browser = web.test_client()
    assert browser.get("/spaces/10000/sign-in").status_code == 404
    assert browser.post("/spaces/1/sign-in", data={"email": ALICE}).status_code == 400
    for email in ("user@example.org", "alice+other@vanderbilt.edu", "alice@vanderbilt.edu.evil.example"):
        assert request_code(browser, email).status_code == 400
    assert not mailbox.deliveries
    assert request_code(browser, ALICE).status_code == 200
    assert request_code(web.test_client(), ALICE).status_code == 429
    assert verify_code(browser, ALICE, "1234").status_code == 400
    for _ in range(5):
        assert verify_code(browser, ALICE, "999999").status_code == 400
    assert verify_code(browser, ALICE).status_code == 429
    clock[0] += timedelta(minutes=10)
    assert request_code(browser, ALICE).status_code == 200
    assert verify_code(browser, ALICE).status_code == 303


def test_delivery_failure_and_staging_fixture(sign_in_app, monkeypatch, tmp_path):
    web, mailbox = sign_in_app
    mailbox.available = False
    browser = web.test_client()
    assert request_code(browser, ALICE).status_code == 503
    assert verify_code(browser, ALICE).status_code == 503
    monkeypatch.setenv("STUDYSPOT_ENV", "staging")
    stage = app.create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "stage.sqlite3"),
        "DATASET": "campus",
        "SECRET_KEY": "test-only-key",
        "TEST_EMAIL_OTP": mailbox,
    })
    visitor = stage.test_client()
    assert report(visitor, 1).location == "/spaces/1/sign-in"
    assert report(visitor, 999).location == "/spaces/999#latest"


def test_supabase_request_and_verified_identity(monkeypatch):
    monkeypatch.setenv("STUDYSPOT_REPORT_EMAIL_LOGIN", "1")
    monkeypatch.setenv("STUDYSPOT_SUPABASE_URL", "https://studyspot-example.supabase.co/")
    monkeypatch.setenv("STUDYSPOT_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture")
    provider = configured_otp()
    assert provider is not None
    user_id = "0d6a60a2-9bef-44e6-b412-e520180ec513"
    profile = {"id": user_id, "email": ALICE, "email_confirmed_at": "2026-12-05T12:00:00Z"}

    def respond(req, timeout):
        assert req.get_method() == "POST" and timeout == 6
        assert req.get_header("Apikey") == "sb_publishable_fixture"
        assert req.full_url.startswith("https://studyspot-example.supabase.co/auth/v1/")
        payload = json.loads(req.data)
        if req.full_url.endswith("/otp"):
            assert payload == {"email": ALICE, "create_user": True}
            return BytesIO(b"{}")
        assert payload == {"email": ALICE, "token": CODE, "type": "email"}
        return BytesIO(json.dumps({"user": profile, "access_token": "unused-fixture"}).encode())

    monkeypatch.setattr(provider.opener, "open", respond)
    assert provider.send(ALICE)
    assert provider.verify(ALICE, CODE) == user_id
    profile["email"] = BOB
    assert provider.verify(ALICE, CODE) is None
    profile["email"] = ALICE
    profile["email_confirmed_at"] = ""
    assert provider.verify(ALICE, CODE) is None
    profile["email_confirmed_at"] = "2026-12-05T12:00:00Z"
    profile["id"] = "not-a-uuid"
    assert provider.verify(ALICE, CODE) is None


@pytest.mark.parametrize(("response", "accepted"), [
    (HTTPError("https://studyspot-example.supabase.co", 403, "fixture", {}, None), False),
    (HTTPError("https://studyspot-example.supabase.co", 429, "fixture", {}, None), None),
    (URLError("fixture timeout"), None),
    (b"{invalid", None),
    (b"[]", None),
])
def test_provider_errors_do_not_send_or_verify_invalid_results(monkeypatch, response, accepted):
    provider = SupabaseEmailOTP("https://studyspot-example.supabase.co", "sb_publishable_fixture")

    def respond(*args, **kwargs):
        if isinstance(response, Exception):
            raise response
        return BytesIO(response)

    monkeypatch.setattr(provider.opener, "open", respond)
    if accepted is None:
        with pytest.raises(OTPUnavailable):
            provider.send(ALICE)
    else:
        assert provider.send(ALICE) is accepted
        assert provider.verify(ALICE, CODE) is None


def test_project_url_and_redirect_restrictions():
    with pytest.raises(ValueError):
        SupabaseEmailOTP("https://another.example/supabase.co", "sb_publishable_fixture")
    assert NoRedirects().redirect_request(None, None, 307, "", {}, "https://other.example") is None
