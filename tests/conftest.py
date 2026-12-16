import importlib
import os
import sys
import tempfile
import types

# Paths like ~/.cache/cd-scrobbler are computed when the modules are imported,
# so point HOME at a throwaway folder before anything imports them. Tests
# then can't touch your real config, token, cache or queue.
os.environ["HOME"] = tempfile.mkdtemp(prefix="cd-scrobbler-tests-")
os.environ.pop("XDG_RUNTIME_DIR", None)

# The discid package needs the libdiscid C library. Tests never read a real
# disc, so stand in a stub when it isn't installed.
try:
    importlib.import_module("discid")
except Exception:
    stub = types.ModuleType("discid")

    class DiscError(Exception):
        pass

    def read(device=None):
        raise DiscError("no CD drive in tests")

    stub.DiscError = DiscError
    stub.read = read
    sys.modules["discid"] = stub
