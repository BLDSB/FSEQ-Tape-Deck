"""Sticky UI field values: the store, the REST surface, and the guarantee that
no project operation can wipe them.

Run directly: python tests/test_prefs.py
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import main
from prefs import Prefs, PrefsError


def build_test_app(root: Path):
    main.CLIPS_DIR = root / "clips"
    main.EXPORTS_DIR = root / "exports"
    main.PROJECT_FILE = root / "project.json"
    main.PREFS_FILE = root / "prefs.json"
    return main.create_app()


def test_store_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "prefs.json"

        prefs = Prefs(path)
        assert prefs.as_dict() == {}

        prefs.update({"console-output-destination": "10.0.1.50", "export-channel-count": 1536})
        prefs.update({"export-seamless-loop": True, "export-step-ms": "25"})

        # A fresh store (as after an app restart) sees everything.
        reloaded = Prefs(path)
        assert reloaded.as_dict() == {
            "console-output-destination": "10.0.1.50",
            "export-channel-count": 1536,
            "export-seamless-loop": True,
            "export-step-ms": "25",
        }

        # null forgets one field and leaves the rest.
        reloaded.update({"export-step-ms": None})
        assert "export-step-ms" not in Prefs(path).as_dict()
        assert Prefs(path).as_dict()["export-channel-count"] == 1536

        print("OK: prefs survive a restart; null forgets a single field")


def test_store_rejects_junk():
    with tempfile.TemporaryDirectory() as tmp:
        prefs = Prefs(Path(tmp) / "prefs.json")

        for bad in (
            {"not a key": 1},
            {"../escape": 1},
            {"nested": {"a": 1}},
            {"listy": [1, 2]},
            {"huge": "x" * 2000},
        ):
            try:
                prefs.update(bad)
            except PrefsError:
                pass
            else:
                raise AssertionError(f"should have been rejected: {bad}")

        # A rejected update changes nothing on disk.
        assert prefs.as_dict() == {}
        print("OK: bad keys, nested values and oversized strings are refused")


def test_corrupt_file_does_not_break_startup():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "prefs.json"
        path.write_text("{ this is not json", encoding="utf-8")
        prefs = Prefs(path)
        assert prefs.as_dict() == {}
        # ...and the next save repairs it.
        prefs.update({"export-channel-count": 512})
        assert json.loads(path.read_text())["export-channel-count"] == 512
        print("OK: a corrupt prefs file falls back to defaults and is rewritten")


def test_rest_flow_and_project_isolation():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = build_test_app(root)

        with TestClient(app) as client:
            assert client.get("/api/prefs").json() == {}

            resp = client.patch(
                "/api/prefs",
                json={"console-output-destination": "192.168.1.42", "export-channel-count": 1024},
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["console-output-destination"] == "192.168.1.42"

            # A second PATCH merges rather than replaces.
            client.patch("/api/prefs", json={"record-universes": "1,2,3"})
            stored = client.get("/api/prefs").json()
            assert stored["export-channel-count"] == 1024
            assert stored["record-universes"] == "1,2,3"

            assert client.patch("/api/prefs", json={"bad key!": 1}).status_code == 400

            # The whole point: starting a new project resets the show, not the
            # rig. (Open is the same code path for prefs -- it never sees them.)
            assert client.post("/api/project/new").status_code == 200
            assert client.get("/api/prefs").json() == stored

        # And they are still there for the next launch of the app.
        assert main.PREFS_FILE.exists()
        assert Prefs(main.PREFS_FILE).as_dict() == stored
        print("OK: prefs merge over REST and survive New Project + a restart")


if __name__ == "__main__":
    test_store_round_trip()
    test_store_rejects_junk()
    test_corrupt_file_does_not_break_startup()
    test_rest_flow_and_project_isolation()
    print("\nAll prefs tests passed.")
