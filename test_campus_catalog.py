"""Verify campus links, honest initial state and separation from sample observations."""
from pathlib import Path

import pytest

import app as studyspot
from test_app import token

pytestmark = pytest.mark.integration


def test_campus_app_starts_with_verified_spaces_and_no_sample_observations(tmp_path, monkeypatch):
    for name in ("schema.sql", "campus-spaces.json"):
        (tmp_path / name).write_bytes((Path(studyspot.__file__).parent / name).read_bytes())
    monkeypatch.setattr(studyspot, "BASE", tmp_path)
    monkeypatch.delenv("STUDYSPOT_DATABASE", raising=False)
    sample = studyspot.create_app({"DATASET": "sample", "SECRET_KEY": "fixture-key"}).test_client()
    assert b"Power outlets" in sample.get("/spaces/1").data
    assert sample.post("/spaces/1/reports", data={
        "csrf_token": token(sample), "crowd": "high", "noise": "loud",
    }).status_code == 303

    campus_app = studyspot.create_app({"DATASET": "campus", "SECRET_KEY": "fixture-key"})
    campus = campus_app.test_client()
    explore = campus.get("/")
    assert explore.data.count(b'class="space"') == 8
    assert b"Vanderbilt study space" in explore.data
    assert b"Library Quiet Zone" not in explore.data
    assert b"Sample campus dataset" not in explore.data
    room = campus.get("/spaces/1")
    assert b"https://www.library.vanderbilt.edu/central/hours/" in room.data
    assert b"https://www.google.com/maps/search/" in room.data
    assert b"Power outlets" not in room.data
    assert b"No updates yet" in campus.get("/spaces/1/live").data
    assert campus.post("/spaces/1/reports", data={
        "csrf_token": token(campus), "crowd": "low", "noise": "quiet",
    }).status_code == 303
    assert b"Not busy" in campus_app.test_client().get("/spaces/1/live").data
    assert b"Very busy" in sample.get("/spaces/1/live").data

    with pytest.raises(ValueError, match="different StudySpot catalog"):
        studyspot.create_app({
            "DATASET": "campus",
            "DATABASE": str(tmp_path / "instance" / "studyspot.sqlite3"),
            "SECRET_KEY": "fixture-key",
        })


@pytest.mark.parametrize(("space_id", "phrase", "filters", "hours_url", "source_url"), [
    (
        7, "Cheek Reading Room", {"study": "individual", "atmosphere": "quiet"},
        "https://www.library.vanderbilt.edu/divinity/about/hours/",
        "https://www.library.vanderbilt.edu/about/quiet-study/",
    ),
    (
        8, "Study Room 405", {"study": "group"},
        "https://www.library.vanderbilt.edu/central/hours/",
        "https://www.library.vanderbilt.edu/services/studyrooms/",
    ),
])
def test_added_campus_spaces_show_up_with_official_links(tmp_path, space_id, phrase, filters, hours_url, source_url):
    campus = studyspot.create_app({
        "DATASET": "campus", "DATABASE": str(tmp_path / "catalog.sqlite3"), "SECRET_KEY": "fixture-key",
    }).test_client()
    results = campus.get("/", query_string={"q": phrase, **filters})
    assert results.data.count(b'class="space"') == 1
    assert phrase.encode() in results.data
    room = campus.get(f"/spaces/{space_id}")
    assert room.status_code == 200
    assert hours_url.encode() in room.data
    assert source_url.encode() in room.data
    assert b"https://www.google.com/maps/search/" in room.data
    assert b"Power outlets" not in room.data
