"""App-level UI preferences: the last value the user typed into each field.

This is deliberately *not* part of a project. A project (project.json /
.ftdproj) describes a show -- its clips and their placements -- and gets
replaced wholesale by New and Open. Preferences describe the rig and the
operator's habits instead: the console's IP, how many channels the controller
wants, the capture frame rate, which network adapter the console is on. Those
stay true across every project, so they live in their own file and no project
operation touches them.

The store is intentionally schema-less: the UI owns the key names (they are the
input element ids) and the meaning of each value, so a new sticky field needs no
server change. Validation here only keeps the file small and well-formed.
"""

import json
import re
from pathlib import Path
from typing import Union

# Keys are UI element ids; keep them to that shape so nothing exotic (dots,
# path separators, unicode lookalikes) ends up as a JSON key.
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

MAX_KEYS = 300
MAX_STRING_LEN = 1024


class PrefsError(ValueError):
    """A rejected preferences update."""


def _check_value(key: str, value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        # JSON can carry NaN/Infinity through Python; those don't round-trip
        # through other readers, so refuse them.
        if value != value or value in (float("inf"), float("-inf")):
            raise PrefsError(f"{key!r}: not a finite number")
        return value
    if isinstance(value, str):
        if len(value) > MAX_STRING_LEN:
            raise PrefsError(f"{key!r}: value is too long")
        return value
    raise PrefsError(f"{key!r}: only text, numbers, booleans and null are allowed")


class Prefs:
    """A flat key/value store of UI field values, persisted as JSON."""

    def __init__(self, path: Union[str, Path]):
        self.path = Path(path)
        self.values: dict = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A hand-edited or truncated prefs file must never stop the app
            # from starting; fall back to defaults and let the next save
            # rewrite it.
            return
        if isinstance(data, dict):
            self.values = {
                k: v
                for k, v in data.items()
                if isinstance(k, str) and _KEY_RE.match(k) and _is_storable(v)
            }

    def as_dict(self) -> dict:
        return dict(self.values)

    def update(self, changes: dict) -> dict:
        """Merge ``changes`` in and persist. A null value forgets that key."""
        if not isinstance(changes, dict):
            raise PrefsError("expected an object of field -> value")

        cleaned = {}
        for key, value in changes.items():
            if not isinstance(key, str) or not _KEY_RE.match(key):
                raise PrefsError(f"{key!r}: not a valid field name")
            cleaned[key] = _check_value(key, value)

        merged = dict(self.values)
        for key, value in cleaned.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value

        if len(merged) > MAX_KEYS:
            raise PrefsError("too many stored fields")

        self.values = merged
        self.save()
        return self.as_dict()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write-then-replace so a crash mid-write can't leave a half file that
        # loses every remembered field.
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.values, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)


def _is_storable(value) -> bool:
    try:
        _check_value("x", value)
    except PrefsError:
        return False
    return True
