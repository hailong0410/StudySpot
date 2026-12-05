"""Vanderbilt email verification and server-side sessions for report submissions."""

from collections.abc import Callable
from hashlib import sha256
import hmac
import json
import os
import re
import secrets
import sqlite3
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from flask import Blueprint, Response, abort, redirect, render_template, request, session, url_for


LOGIN_SESSION_SECONDS = 8 * 60 * 60
ADDRESS = re.compile(r"[a-z0-9][a-z0-9._'-]{0,63}@vanderbilt\.edu", re.ASCII)
PROJECT_URL = re.compile(r"https://[a-z0-9-]+\.supabase\.co", re.ASCII)


class OTPUnavailable(Exception):
    """The identity provider cannot handle this request right now."""


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep codes and API headers confined to the configured Auth origin.
        return None


class SupabaseEmailOTP:
    def __init__(self, url: str, publishable_key: str) -> None:
        self.url = url.rstrip("/")
        if not PROJECT_URL.fullmatch(self.url) or not publishable_key.startswith("sb_publishable_"):
            raise ValueError("Configure a Supabase project URL and publishable key for email login.")
        self.key = publishable_key
        self.opener = build_opener(NoRedirects())

    def _post(self, action: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        req = Request(
            f"{self.url}/auth/v1/{action}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"apikey": self.key, "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=6) as response:
                data = json.loads(response.read(131072))
        except HTTPError as error:
            if error.code in (400, 403, 422):
                return None
            raise OTPUnavailable from None
        except (URLError, TimeoutError, ValueError):
            raise OTPUnavailable from None
        if not isinstance(data, dict):
            raise OTPUnavailable
        return data

    def send(self, email: str) -> bool:
        return self._post("otp", {"email": email, "create_user": True}) is not None

    def verify(self, email: str, code: str) -> str | None:
        verified = self._post("verify", {"email": email, "token": code, "type": "email"})
        user = (verified or {}).get("user")
        if not isinstance(user, dict) or campus_email(user.get("email", "")) != email:
            return None
        if not user.get("email_confirmed_at"):
            return None
        try:
            return str(UUID(user.get("id", "")))
        except (ValueError, TypeError, AttributeError):
            return None


def configured_otp() -> SupabaseEmailOTP | None:
    if os.environ.get("STUDYSPOT_REPORT_EMAIL_LOGIN") != "1":
        return None
    return SupabaseEmailOTP(
        os.environ.get("STUDYSPOT_SUPABASE_URL", ""),
        os.environ.get("STUDYSPOT_SUPABASE_PUBLISHABLE_KEY", ""),
    )


def campus_email(value: str) -> str | None:
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    return email if ADDRESS.fullmatch(email) else None


def private_key(signing_key: str | bytes, purpose: str, value: str) -> str:
    key = signing_key.encode("utf-8") if isinstance(signing_key, str) else signing_key
    return hmac.digest(key, f"{purpose}:{value}".encode(), "sha256").hex()


def session_digest() -> str | None:
    token = session.get("report_login")
    return sha256(token.encode()).hexdigest() if isinstance(token, str) else None


def signed_in_reporter(db: sqlite3.Connection, now: float) -> str | None:
    sid = session_digest()
    if sid is None:
        return None
    row = db.execute(
        "SELECT reporter FROM report_signins WHERE token_digest=? AND expires_at > ?", (sid, now),
    ).fetchone()
    return row[0] if row is not None else None


def limit_attempt(
    db: sqlite3.Connection, signing_key: str | bytes, action: str, email: str, now: float,
) -> bool:
    email_limit, email_window = (1, 60) if action == "send" else (5, 600)
    network_limit = 12 if action == "send" else 30
    rules = [
        (private_key(signing_key, action + "-email", email), email_limit, email_window),
        (private_key(signing_key, action + "-network", request.remote_addr or ""), network_limit, 300),
    ]
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM report_login_limits WHERE expires_at <= ?", (now,))
        for key, limit, _ in rules:
            existing = db.execute("SELECT attempts FROM report_login_limits WHERE source=?", (key,)).fetchone()
            if existing and existing[0] >= limit:
                return False
        db.executemany(
            """INSERT INTO report_login_limits(source, attempts, expires_at) VALUES (?,1,?)
               ON CONFLICT(source) DO UPDATE SET attempts=attempts+1""",
            [(key, now + window) for key, _, window in rules],
        )
    return True


def email_login_routes(
    provider: SupabaseEmailOTP, get_db: Callable[[], sqlite3.Connection],
    timestamp: Callable[[], float], verify_csrf: Callable[[], None], signing_key: str | bytes,
) -> Blueprint:
    routes = Blueprint("email_login", __name__)

    def ensure_space(space_id: int) -> None:
        if get_db().execute("SELECT 1 FROM study_spaces WHERE id=?", (space_id,)).fetchone() is None:
            abort(404)

    def page(space_id: int, *, email: str | None = None, message: str = "", status: int = 200):
        return Response(
            render_template("email-login.html", space_id=space_id, email=email, message=message),
            status=status,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    def room(space_id: int):
        return redirect(url_for("detail", space_id=space_id, _anchor="report"), code=303)

    @routes.get("/spaces/<int:space_id>/sign-in")
    def sign_in(space_id: int):
        ensure_space(space_id)
        return page(space_id)

    @routes.post("/spaces/<int:space_id>/sign-in")
    def request_code(space_id: int):
        ensure_space(space_id)
        verify_csrf()
        email = campus_email(request.form.get("email", ""))
        if email is None:
            return page(space_id, message="Enter your @vanderbilt.edu email address.", status=400)
        if not limit_attempt(get_db(), signing_key, "send", email, timestamp()):
            return page(space_id, email=email, message="Wait a moment before requesting another code.", status=429)
        try:
            accepted = provider.send(email)
        except OTPUnavailable:
            accepted = False
        if not accepted:
            return page(space_id, message="A code could not be sent. Please try again shortly.", status=503)
        return page(space_id, email=email, message="Check your Vanderbilt inbox for the six-digit code.")

    @routes.post("/spaces/<int:space_id>/sign-in/verify")
    def verify_code(space_id: int):
        ensure_space(space_id)
        verify_csrf()
        email = campus_email(request.form.get("email", ""))
        code = request.form.get("code", "").strip()
        if email is None or not re.fullmatch(r"[0-9]{6}", code):
            return page(space_id, email=email, message="Enter a six-digit code for your Vanderbilt email.", status=400)
        if not limit_attempt(get_db(), signing_key, "verify", email, timestamp()):
            return page(space_id, email=email, message="Too many attempts. Please wait before trying again.", status=429)
        try:
            user_id = provider.verify(email, code)
        except OTPUnavailable:
            return page(space_id, email=email, message="Sign-in is temporarily unavailable.", status=503)
        if user_id is None:
            return page(space_id, email=email, message="That code is invalid or expired. Try again or request a new one.", status=400)

        token = secrets.token_urlsafe(32)
        db = get_db()
        with db:
            db.execute("DELETE FROM report_signins WHERE token_digest=? OR expires_at <= ?",
                       (session_digest(), timestamp()))
            db.execute("INSERT INTO report_signins VALUES (?,?,?)", (
                sha256(token.encode()).hexdigest(),
                private_key(signing_key, "verified-reporter", user_id),
                timestamp() + LOGIN_SESSION_SECONDS,
            ))
        session.clear()
        session["report_login"] = token
        return room(space_id)

    @routes.post("/spaces/<int:space_id>/sign-out")
    def sign_out(space_id: int):
        ensure_space(space_id)
        verify_csrf()
        db = get_db()
        with db:
            db.execute("DELETE FROM report_signins WHERE token_digest=?", (session_digest(),))
        session.clear()
        return room(space_id)

    return routes
