"""The offline queue must never lose a scrobble to a network outage."""

import json
import time

import pytest
import requests

import offline_queue as q


@pytest.fixture(autouse=True)
def queue_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(q, "QUEUE_FILE", tmp_path / "queue.jsonl")
    monkeypatch.setattr(q, "LOCK_FILE", tmp_path / "queue.lock")
    monkeypatch.setattr(q, "FLUSH_LOCK_FILE", tmp_path / "queue.flush.lock")


def entry(title, backend="listenbrainz", age_days=0):
    return {"backend": backend, "listen_type": "single",
            "track": {"title": title, "artist": "Artist"},
            "listened_at": int(time.time() - age_days * 86400)}


def titles():
    return [e["track"]["title"] for e in q.load_queue()]


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(f"HTTP {status}", response=response)


def raise_(exc):
    def submit(e):
        raise exc
    return submit


def test_successful_submit_empties_queue():
    q.enqueue(entry("A"))
    sent = []
    ok, remaining, dropped = q.flush_queue(lambda e: sent.append(e["track"]["title"]))
    assert sent == ["A"]
    assert remaining == 0 and dropped == []
    assert titles() == []


def test_network_errors_keep_entries_and_dont_count():
    q.enqueue(entry("A"))
    q.enqueue(entry("B"))
    for _ in range(10):  # far more than the old 3-attempt limit
        q.flush_queue(raise_(requests.ConnectionError("offline")))
    assert titles() == ["A", "B"]
    assert all(e["retries"] == 0 for e in q.load_queue())


def test_network_error_skips_rest_of_that_backend_only():
    q.enqueue(entry("LB1"))
    q.enqueue(entry("LB2"))
    q.enqueue(entry("LF1", backend="lastfm"))
    tried = []

    def submit(e):
        tried.append(e["track"]["title"])
        if e["backend"] == "listenbrainz":
            raise requests.ConnectionError("offline")

    q.flush_queue(submit)
    # LB2 isn't attempted once LB is known to be down; Last.fm still is
    assert tried == ["LB1", "LF1"]
    assert titles() == ["LB1", "LB2"]


def test_rejected_entry_is_dropped_with_reason():
    q.enqueue(entry("Bad"))
    ok, remaining, dropped = q.flush_queue(raise_(http_error(400)))
    assert remaining == 0
    assert [d["track"]["title"] for d in dropped] == ["Bad"]
    assert "400" in dropped[0]["drop_reason"]


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_auth_rate_limit_and_server_errors_are_retried(status):
    q.enqueue(entry("A"))
    ok, remaining, dropped = q.flush_queue(raise_(http_error(status)))
    assert dropped == [] and titles() == ["A"]
    assert q.load_queue()[0]["retries"] > 0


def test_retry_waits_for_backoff():
    q.enqueue(entry("A"))
    q.flush_queue(raise_(http_error(500)))
    tried = []
    q.flush_queue(lambda e: tried.append(e))  # immediately after: still backing off
    assert tried == []
    assert titles() == ["A"]


def test_old_lastfm_entries_expire_but_listenbrainz_entries_dont():
    q.enqueue(entry("Old LF", backend="lastfm", age_days=20))
    q.enqueue(entry("Old LB", backend="listenbrainz", age_days=400))
    q.enqueue(entry("Recent LF", backend="lastfm", age_days=1))
    ok, remaining, dropped = q.flush_queue(raise_(requests.ConnectionError("offline")))
    assert [d["track"]["title"] for d in dropped] == ["Old LF"]
    assert titles() == ["Old LB", "Recent LF"]


def test_entry_added_during_flush_survives():
    q.enqueue(entry("A"))

    def submit(e):
        q.enqueue(entry("Added meanwhile"))  # e.g. the monitor scrobbling

    q.flush_queue(submit)
    assert titles() == ["Added meanwhile"]


def test_only_one_flush_runs_at_a_time():
    q.enqueue(entry("A"))
    tried = []
    with q._locked(q.FLUSH_LOCK_FILE):
        ok, remaining, dropped = q.flush_queue(lambda e: tried.append(e))
    assert tried == [] and remaining == 1


def test_corrupt_line_does_not_lose_other_entries():
    q.QUEUE_FILE.write_text(json.dumps(entry("A")) + "\n{not json\n"
                            + json.dumps(entry("B")) + "\n")
    assert titles() == ["A", "B"]


def test_entries_from_older_versions_get_ids_and_flush():
    legacy = [entry("A"), entry("B")]  # written before entries had ids
    q.QUEUE_FILE.write_text("".join(json.dumps(e) + "\n" for e in legacy))
    sent = []

    def submit(e):
        sent.append(e["track"]["title"])
        if e["track"]["title"] == "B":
            raise http_error(500)

    q.flush_queue(submit)
    assert sent == ["A", "B"]
    assert titles() == ["B"]
    assert q.load_queue()[0].get("id")
