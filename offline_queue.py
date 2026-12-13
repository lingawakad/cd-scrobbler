"""Offline queue: store failed scrobbles and retry later.

Entries stay queued until they are submitted, rejected outright by the
service, or too old for the service to accept. Network failures never
count against an entry, so being offline for a while doesn't lose scrobbles.
"""

import fcntl
import json
import os
import time
import uuid
from contextlib import contextmanager

from musicbrainz import CACHE_DIR

QUEUE_FILE = CACHE_DIR / "queue.jsonl"
LOCK_FILE = CACHE_DIR / "queue.lock"
FLUSH_LOCK_FILE = CACHE_DIR / "queue.flush.lock"

# Last.fm ignores scrobbles more than 14 days old. ListenBrainz accepts
# old listens, so its entries don't expire.
MAX_AGE = {"lastfm": 14 * 24 * 3600}
# Give up after this many failures that weren't network errors
# (e.g. repeated server errors).
MAX_RETRIES = 20
INITIAL_RETRY_DELAY = 30  # seconds; doubles after each failed attempt
MAX_RETRY_DELAY = 3600


@contextmanager
def _locked(path, blocking=True):
    """Hold an exclusive flock on *path*; yields False if non-blocking and busy."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        try:
            fcntl.flock(fd, flags)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)  # closing releases the lock


def load_queue() -> list[dict]:
    """Load pending scrobbles from the queue file, skipping corrupt lines."""
    try:
        text = QUEUE_FILE.read_text()
    except FileNotFoundError:
        return []
    entries = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # one bad line shouldn't discard the whole queue
    return entries


def save_queue(entries: list[dict]) -> None:
    """Atomically replace the queue file with *entries*."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE_FILE.with_name(QUEUE_FILE.name + ".tmp")
    with open(tmp, "w") as f:
        for e in entries:
            f.write(json.dumps(e) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, QUEUE_FILE)


def enqueue(entry: dict) -> None:
    """Add a scrobble entry to the queue."""
    entry.setdefault("id", uuid.uuid4().hex)
    entry.setdefault("retries", 0)
    entry.setdefault("queued_at", time.time())
    with _locked(LOCK_FILE):
        queue = load_queue()
        queue.append(entry)
        save_queue(queue)


def _classify(exc: Exception) -> str:
    """Sort a submission error into 'network', 'permanent' or 'retry'."""
    import requests

    try:
        import pylast
        if isinstance(exc, pylast.NetworkError):
            return "network"
    except ImportError:
        pass
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return "network"
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        code = exc.response.status_code
        # 4xx means the service rejected this entry, except auth problems
        # (fixable by the user) and rate limiting / timeouts (transient).
        if 400 <= code < 500 and code not in (401, 403, 408, 429):
            return "permanent"
        return "retry"
    if isinstance(exc, ValueError):
        return "permanent"  # malformed entry
    if isinstance(exc, OSError):
        return "network"
    return "retry"


def _expired(entry: dict, now: float) -> bool:
    max_age = MAX_AGE.get(entry.get("backend", "listenbrainz"))
    if max_age is None:
        return False
    ts = entry.get("listened_at") or entry.get("queued_at") or now
    return now - ts > max_age


def flush_queue(submit_fn) -> tuple[int, int, list[dict]]:
    """Try to submit queued entries.

    Returns (success_count, remaining_count, dropped_entries). Dropped
    entries carry a "drop_reason" key. If another process is already
    flushing, does nothing and returns (0, current size, []).
    """
    with _locked(FLUSH_LOCK_FILE, blocking=False) as got_lock:
        if not got_lock:
            return 0, queue_size(), []

        with _locked(LOCK_FILE):
            snapshot = load_queue()
            # Entries written by older versions have no id; give them one
            # on disk so the merge below can match them.
            if any("id" not in e for e in snapshot):
                for e in snapshot:
                    e.setdefault("id", uuid.uuid4().hex)
                save_queue(snapshot)
        if not snapshot:
            return 0, 0, []

        now = time.time()
        done_ids: set[str] = set()   # submitted or dropped
        updated: dict[str, dict] = {}
        dropped: list[dict] = []
        down_backends: set[str] = set()
        success = 0

        for entry in snapshot:
            eid = entry["id"]
            backend = entry.get("backend", "listenbrainz")

            if _expired(entry, now):
                entry["drop_reason"] = "too old for the service to accept"
                dropped.append(entry)
                done_ids.add(eid)
                continue
            if backend in down_backends:
                updated[eid] = entry
                continue

            retries = entry.get("retries", 0)
            if retries:
                delay = min(INITIAL_RETRY_DELAY * 2 ** (retries - 1), MAX_RETRY_DELAY)
                if now - entry.get("queued_at", 0) < delay:
                    updated[eid] = entry
                    continue

            try:
                submit_fn(entry)
            except Exception as e:
                kind = _classify(e)
                if kind == "network":
                    # Service unreachable: don't count it, and skip the rest
                    # of this backend's entries instead of timing out on each.
                    down_backends.add(backend)
                    updated[eid] = entry
                elif kind == "permanent" or retries + 1 >= MAX_RETRIES:
                    entry["drop_reason"] = f"{type(e).__name__}: {e}"
                    dropped.append(entry)
                    done_ids.add(eid)
                else:
                    entry["retries"] = retries + 1
                    entry["queued_at"] = now
                    updated[eid] = entry
            else:
                success += 1
                done_ids.add(eid)

        # Merge with entries enqueued while we were submitting.
        with _locked(LOCK_FILE):
            remaining = [updated.get(e.get("id"), e) for e in load_queue()
                         if e.get("id") not in done_ids]
            save_queue(remaining)

        return success, len(remaining), dropped


def queue_size() -> int:
    """Return the number of pending entries in the queue."""
    return len(load_queue())
