"""When the playback monitor decides a track has been listened to.

Each test scripts a listening session as mpv would report it, one poll per
second, and records what the monitor scrobbles. A track counts once it has
played for half its length or 4 minutes, whichever is shorter.
"""

import pytest
import requests

import cdscrobble
import offline_queue

MIN = 60


def make_info(*lengths_s):
    return {"title": "Album", "artist": "Artist", "release_mbid": "",
            "tracks": [{"position": str(i), "title": f"T{i}", "length_ms": s * 1000}
                       for i, s in enumerate(lengths_s, 1)]}


class Session:
    """Builds the sequence of (status, position) that mpv reports each second."""

    def __init__(self):
        self.polls = []
        self.pos = 1.0  # mpv reports 0 before playback starts

    def play(self, seconds):
        for _ in range(seconds):
            self.polls.append(("Playing", self.pos))
            self.pos += 1
        return self

    def pause(self, seconds):
        self.polls += [("Paused", self.pos)] * seconds
        return self

    def seek(self, position_s):
        self.pos = position_s
        return self

    def stop(self):
        self.polls.append(("Stopped", self.pos))
        return self


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run the monitor over a Session; return what was scrobbled."""
    monkeypatch.setattr(offline_queue, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(offline_queue, "QUEUE_FILE", tmp_path / "queue.jsonl")
    monkeypatch.setattr(offline_queue, "LOCK_FILE", tmp_path / "queue.lock")

    def _run(info, session, lb_fails=False):
        clock = [1_000_000.0]  # the monitor treats a time of 0 as "not started"
        monkeypatch.setattr(cdscrobble.time, "time", lambda: clock[0])
        monkeypatch.setattr(cdscrobble.time, "sleep",
                            lambda s: clock.__setitem__(0, clock[0] + s))

        polls = iter(session.polls)
        current = {}

        def get_status(sock):
            try:
                current["status"], current["pos"] = next(polls)
            except StopIteration:
                raise ConnectionError("mpv exited")
            return current["status"]

        monkeypatch.setattr(cdscrobble, "mpv_get_status", get_status)
        monkeypatch.setattr(cdscrobble, "mpv_get_position", lambda sock: current["pos"])

        scrobbles = {"lb": [], "lf": []}

        def lb_submit(track, ts, token):
            if lb_fails:
                raise requests.ConnectionError("offline")
            scrobbles["lb"].append((track["title"], ts))

        monkeypatch.setattr(cdscrobble, "lb_submit_listen", lb_submit)
        monkeypatch.setattr(cdscrobble, "lf_submit_listen",
                            lambda track, ts, cfg: scrobbles["lf"].append((track["title"], ts)))
        for name in ("lb_submit_playing_now", "lb_clear_playing_now",
                     "lf_submit_playing_now", "lf_clear_playing_now"):
            monkeypatch.setattr(cdscrobble, name, lambda *a, **k: None)
        monkeypatch.setattr(cdscrobble, "_lb_token", lambda cfg: "token")

        class Cfg:
            lastfm_enabled = True

        cdscrobble._monitor_and_scrobble(info, "/unused.sock", False, False, Cfg())
        scrobbles["titles"] = [title for title, _ in scrobbles["lf"]]
        return scrobbles

    return _run


def test_whole_disc_scrobbles_every_track_once_in_order(run):
    info = make_info(3 * MIN, 4 * MIN, 2 * MIN)
    result = run(info, Session().play(9 * MIN + 5).stop())
    assert result["titles"] == ["T1", "T2", "T3"]
    assert result["lb"] == result["lf"]  # both services get the same scrobbles
    times = [ts for _, ts in result["lf"]]
    assert times == sorted(times) and len(set(times)) == 3


def test_skipping_early_does_not_scrobble(run):
    info = make_info(3 * MIN, 3 * MIN)
    session = Session().play(30).seek(3 * MIN + 1).play(2 * MIN).stop()
    assert run(info, session)["titles"] == ["T2"]


def test_skipping_after_half_the_track_scrobbles(run):
    info = make_info(3 * MIN, 3 * MIN)
    session = Session().play(2 * MIN).seek(3 * MIN + 1).play(10).stop()
    assert run(info, session)["titles"] == ["T1"]


def test_long_track_needs_four_minutes_not_half(run):
    info = make_info(20 * MIN, 3 * MIN)
    short = Session().play(3 * MIN).seek(20 * MIN + 1).play(5).stop()
    assert run(info, short)["titles"] == []
    enough = Session().play(5 * MIN).seek(20 * MIN + 1).play(5).stop()
    assert run(info, enough)["titles"] == ["T1"]


def test_stopping_mid_track_scrobbles_if_played_enough(run):
    info = make_info(3 * MIN, 3 * MIN)
    assert run(info, Session().play(2 * MIN).stop())["titles"] == ["T1"]
    assert run(info, Session().play(30).stop())["titles"] == []


def test_time_paused_does_not_count_as_listening(run):
    info = make_info(3 * MIN, 3 * MIN)
    # 20 s played, a long pause, 20 s more: 40 s of a 3-minute track
    session = Session().play(20).pause(5 * MIN).play(20).seek(3 * MIN + 1).play(5).stop()
    assert run(info, session)["titles"] == []


def test_play_before_and_after_a_pause_adds_up(run):
    info = make_info(3 * MIN, 3 * MIN)
    # 60 s + 60 s = 2 minutes of a 3-minute track
    session = Session().play(MIN).pause(30).play(MIN).seek(3 * MIN + 1).play(5).stop()
    assert run(info, session)["titles"] == ["T1"]


def test_pausing_never_scrobbles_a_track_twice(run):
    info = make_info(3 * MIN, 3 * MIN)
    session = (Session().play(2 * MIN).pause(10).play(10).pause(10).play(10)
               .seek(3 * MIN + 1).play(5).stop())
    assert run(info, session)["titles"] == ["T1"]


def test_failed_scrobble_is_queued_not_lost(run):
    info = make_info(3 * MIN, 3 * MIN)
    result = run(info, Session().play(6 * MIN + 5).stop(), lb_fails=True)
    queued = offline_queue.load_queue()
    assert [(e["backend"], e["track"]["title"]) for e in queued] == \
        [("listenbrainz", "T1"), ("listenbrainz", "T2")]
    assert result["titles"] == ["T1", "T2"]  # Last.fm unaffected


def test_tracks_of_30_seconds_or_less_skip_lastfm_only(run):
    # Last.fm requires tracks longer than 30 s; ListenBrainz has no minimum
    info = make_info(20, 3 * MIN)
    result = run(info, Session().play(20 + 2 * MIN).stop())
    assert [title for title, _ in result["lb"]] == ["T1", "T2"]
    assert result["titles"] == ["T2"]


def test_tracks_just_over_30_seconds_go_to_both(run):
    info = make_info(31, 3 * MIN)
    result = run(info, Session().play(31 + 2 * MIN).stop())
    assert [title for title, _ in result["lb"]] == ["T1", "T2"]
    assert result["titles"] == ["T1", "T2"]
