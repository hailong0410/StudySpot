"""Two-client integration checks for the StudySpot observation feed."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import sqlite3
from threading import Barrier

import pytest

import app as studyspot
from test_app import token

pytestmark = pytest.mark.integration


def test_live_feed_updates_after_another_client_posts(client, app):
    viewer = app.test_client()
    page = viewer.get("/spaces/1")
    assert b'data-live-observations="/spaces/1/live"' in page.data
    assert b"live-observations.js" in page.data

    initial = app.test_client().get("/spaces/1/live")
    assert b"No updates yet" in initial.data
    assert initial.headers["Cache-Control"] == "no-store"
    assert "Set-Cookie" not in initial.headers

    response = client.post("/spaces/1/reports", data={
        "csrf_token": token(client), "crowd": "high", "noise": "loud",
    })
    assert response.status_code == 303
    updated = viewer.get("/spaces/1/live")
    assert b"Very busy" in updated.data and b"Loud" in updated.data
    assert b"Recent observation" in updated.data
    assert b"No updates yet" in viewer.get("/spaces/2/live").data
    assert viewer.get("/spaces/99999/live").status_code == 404


def test_live_feed_becomes_stale_without_another_report(client, monkeypatch):
    now = datetime(2026, 11, 11, 18, tzinfo=timezone.utc)
    monkeypatch.setattr(studyspot, "utc_now", lambda: now)
    client.post("/spaces/1/reports", data={
        "csrf_token": token(client), "crowd": "low", "noise": "quiet",
    })
    now += timedelta(minutes=59, seconds=59)
    assert b'class="fresh"' in client.get("/spaces/1/live").data
    now += timedelta(seconds=1)
    feed = client.get("/spaces/1/live")
    assert b'class="stale"' in feed.data
    assert b"at least 60 minutes old" in feed.data


def test_home_statuses_after_simultaneous_reports_and_at_staleness_boundary(app, monkeypatch):
    now = datetime(2026, 11, 11, 18, tzinfo=timezone.utc)
    monkeypatch.setattr(studyspot, "utc_now", lambda: now)
    viewer = app.test_client()
    assert b'data-space-statuses="/spaces/statuses"' in viewer.get("/").data
    initial = app.test_client().get("/spaces/statuses")
    assert initial.json == {}
    assert initial.headers["Cache-Control"] == "no-store"
    assert "Set-Cookie" not in initial.headers

    ready = Barrier(2, timeout=5)

    def publish(crowd, address):
        client = app.test_client()
        fields = {"csrf_token": token(client), "crowd": crowd, "noise": "quiet"}
        ready.wait()
        return client.post("/spaces/1/reports", data=fields, environ_overrides={"REMOTE_ADDR": address}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        writes = [pool.submit(publish, "low", "192.0.2.1"), pool.submit(publish, "high", "192.0.2.2")]
        assert [result.result() for result in writes] == [303, 303]

    statuses = viewer.get("/spaces/statuses").json
    assert list(statuses) == ["1"]
    latest = statuses["1"]
    assert latest["crowd"] in ("Not busy", "Very busy")
    assert latest["crowd"].encode() in viewer.get("/spaces/1/live").data.split(b"Recent observations", 1)[0]
    assert (latest["noise"], latest["age"], latest["stale"]) == ("Quiet", "Just now", False)
    now += timedelta(minutes=60)
    assert viewer.get("/spaces/statuses").json["1"]["stale"] is True


class SearchResults(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            space_id = dict(attrs).get("data-space-id")
            if space_id is not None:
                self.ids.append(int(space_id))


def result_ids(response):
    results = SearchResults()
    results.feed(response.get_data(as_text=True))
    return results.ids


def test_find_now_ranks_fresh_reports_and_preserves_filters(app, client, monkeypatch):
    now = datetime(2026, 12, 6, 3, tzinfo=timezone.utc)
    monkeypatch.setattr(studyspot, "utc_now", lambda: now)
    reports = (
        (1, "low", "quiet", 12),     # This space drops once its report is an hour old.
        (2, "low", "loud", 1),      # Fresh, but noisy.
        (3, "medium", "quiet", 5),
        (4, "low", "quiet", 7),     # More recent than space 1.
        (5, "low", "quiet", 60),    # Old reports must not outrank fresh ones.
        (6, "low", "quiet", 1),
        (6, "high", "loud", 0),     # Only this space's newest report counts.
    )
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executemany(
            "INSERT INTO status_reports(space_id, crowd, noise, created_at) VALUES (?, ?, ?, ?)",
            [(space, crowd, noise, (now - timedelta(minutes=age)).isoformat())
             for space, crowd, noise, age in reports],
        )

    page = client.get("/?sort=now")
    assert b'<button type="submit" name="sort" value="now">Find a spot now</button>' in page.data
    assert b"Find spaces" not in page.data
    assert b"Not busy" in page.data and b"Current conditions unknown" in page.data
    assert result_ids(page) == [4, 1, 3, 2, 6, 8, 7, 5]
    assert result_ids(client.get("/?sort=now&study=individual&atmosphere=quiet")) == [1, 3, 6]
    assert result_ids(client.get("/?sort=now&q=Courtyard")) == [5]
    assert result_ids(client.get("/?sort=now&q=Graduate&study=individual&atmosphere=quiet")) == [3]
    assert result_ids(client.get("/")) == [8, 7, 5, 2, 3, 1, 6, 4]

    public_status = client.get("/spaces/statuses").json
    assert "rank" not in public_status["1"]
    ranked_status = client.get("/spaces/statuses?sort=now").json
    assert ranked_status["4"]["rank"] == 0
    assert ranked_status["5"]["stale"] and "rank" not in ranked_status["5"]
    assert "7" not in ranked_status

    now += timedelta(minutes=48)
    ranked_status = client.get("/spaces/statuses?sort=now").json
    assert ranked_status["1"]["stale"] and "rank" not in ranked_status["1"]
    assert result_ids(client.get("/?sort=now")) == [4, 3, 2, 6, 8, 7, 5, 1]
