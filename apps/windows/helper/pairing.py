"""Local pairing store for the Windows helper prototype.

Only opaque ``stable_key`` values (``sha256(instance_id)[:16]``) belong here.
Instance IDs, serial numbers, VID/PID pairs and computer names are never
written to disk; the installed helper stores the file under the user's local
application data directory.

This module does not decide whether a device is paired. ``SessionMachine``
does that during ``attach`` using ``device.key``; ``control()`` does not
consult the pairing store at all.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
import threading
from pathlib import Path

VERSION = 1
_MAX_KEY_LENGTH = 64


def default_path() -> Path:
    """Return the per-user path used by the installed helper.

    The repository-local fallback keeps the development runtime usable on
    non-Windows hosts and in source checkouts without a profile directory.
    """
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "ScreenBridge" / "pairing.json"
    return Path(__file__).resolve().parents[3] / "work" / "pairing.json"


class PairingError(ValueError):
    """Raised when a caller tries to store something that is not an opaque key."""


def _check_key(key: object) -> str:
    if not isinstance(key, str) or not key or len(key) > _MAX_KEY_LENGTH:
        raise PairingError("pairing key must be a non-empty bounded string")
    if any(ch in key for ch in ("\\", "/", "\x00", "\n", "\r")):
        raise PairingError("pairing key must be an opaque stable_key, not a device path")
    return key


class PairingStore:
    """Thread-safe, atomically persisted set of paired stable keys."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else default_path()
        self._lock = threading.Lock()
        self._keys: set[str] = set()
        self._load()

    @property
    def path(self) -> Path:
        return self._path

    def _load(self) -> None:
        with self._lock:
            self._keys = self._read(self._path)

    @staticmethod
    def _read(path: Path, *, editing=False) -> set[str]:
        """Missing or damaged files degrade to an empty set, never a crash."""
        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except FileNotFoundError:
            return set()
        except OSError:
            if editing:
                raise
            return set()
        except (ValueError, UnicodeError):
            return set()
        if not isinstance(data, dict) or data.get("version") != VERSION:
            return set()
        keys = data.get("paired_keys")
        if not isinstance(keys, list):
            return set()
        result: set[str] = set()
        for key in keys:
            try:
                result.add(_check_key(key))
            except PairingError:
                continue
        return result

    @contextmanager
    def _edit(self):
        # Two helper processes can finish first-use setup at the same time.
        # Lock a separate file: os.replace changes the identity of pairing.json.
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.with_suffix(self._path.suffix + ".lock").open("a+b") as lock_file:
                lock_file.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                # Closing the descriptor releases the lock even if persistence fails.
                original = self._read(self._path, editing=True)
                keys = original.copy()
                yield keys
                if keys != original:
                    self._write(keys)
                self._keys = keys

    def _write(self, keys) -> None:
        payload = json.dumps(
            {"version": VERSION, "paired_keys": sorted(keys)},
            sort_keys=True,
            indent=2,
        ) + "\n"
        tmp = self._path.with_name(self._path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self._path)

    def load(self) -> set[str]:
        """Re-read from disk and return a copy of the paired keys."""
        self._load()
        with self._lock:
            return set(self._keys)

    def keys(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._keys)

    def contains(self, key: str) -> bool:
        _check_key(key)
        with self._lock:
            return key in self._keys

    def add(self, key: str) -> None:
        _check_key(key)
        with self._edit() as keys:
            keys.add(key)

    def forget(self, key: str) -> None:
        _check_key(key)
        with self._edit() as keys:
            keys.discard(key)

    def clear(self) -> None:
        with self._edit() as keys:
            keys.clear()
