# AGENTS.md

## Ask first

Ask before pushing to `main`, force-pushing, or tagging a release.

## Rules this code depends on

- A network error must never lose a scrobble: queue it with
  `offline_queue.enqueue` and let `flush_queue` retry it.
- Write files that hold credentials with mode 0600 (`config.restrict_permissions`).
  Never commit a real `config` or `.lbtoken`, or put tokens in logs or test data.
- The version lives only in `config.__version__`.
- A new module must be added to `py-modules` in `pyproject.toml`, or the
  installed `cdscrobble` won't find it.
- When commands, options, setup steps or file paths change, update `README.md`
  in the same commit.

## Checks

Install the test tools with `pip install -e '.[test]'`.

```sh
python -m pytest
python -m pyflakes *.py tests/*.py
for c in lookup play cache history queue control "lastfm login" "lastfm set-key"; do
    python cdscrobble.py $c --help > /dev/null || echo "FAILED: $c"
done
python -m build --wheel   # only if pyproject.toml changed
```

## Testing without a CD drive or accounts

- Point `HOME` at a temporary folder, so the real config, token, cache, queue
  and logs stay untouched. The mpv socket follows `XDG_RUNTIME_DIR` instead;
  unset it or point it at a temporary folder too.
- Without `libdiscid` installed, put a stub `discid` module on `PYTHONPATH`
  with a `DiscError` class and a `read()` that raises it.
- To exercise the monitor, replace `mpv_get_status` and `mpv_get_position` in
  `cdscrobble` with fakes and the backends' `submit_*` functions with
  recorders. A fake clock must start above 0: the monitor treats a start
  time of 0 as "not started".
- Never send real scrobbles.
- `tests/test_monitor.py` has a `Session` helper that scripts playback one
  poll per second; use it for new monitor tests.
