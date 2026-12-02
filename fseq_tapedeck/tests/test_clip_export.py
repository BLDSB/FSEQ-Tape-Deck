"""Quick export: send one recording straight out as its own .fseq, with no
timeline involved.

Run directly: python tests/test_clip_export.py
"""

import json
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import main
from exports import safe_export_stem, unique_export_stem
from fseq import FSEQReader, FSEQWriter


def build_test_app(root: Path):
    main.CLIPS_DIR = root / "clips"
    main.EXPORTS_DIR = root / "exports"
    main.PROJECT_FILE = root / "project.json"
    main.PREFS_FILE = root / "prefs.json"
    return main.create_app()


def make_clip(app, name: str, level: int = 128, frames: int = 8) -> str:
    """Write a clip straight into the library, the way the recorder would.

    Deliberately not driven through /api/record: that opens a real sACN
    listener, and on a machine with anything live on universe 1 the recorded
    values are whatever the network happened to be sending. These tests assert
    on exact channel values, so the clip has to be built, not captured.
    """
    clip_id = str(uuid.uuid4())
    clips_dir = Path(app.state.clips_dir)
    clips_dir.mkdir(parents=True, exist_ok=True)

    writer = FSEQWriter(clips_dir / f"{clip_id}.fseq", channel_count=512, step_ms=20)
    try:
        for _ in range(frames):
            writer.write_frame(bytes([level] * 512))
    finally:
        writer.close()

    (clips_dir / f"{clip_id}.json").write_text(json.dumps({
        "clip_id": clip_id,
        "name": name,
        "universes": [1],
        "channel_count": 512,
        "frame_count": frames,
        "step_ms": 20,
        "protocol": "sacn",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2))
    return clip_id


def test_naming_helpers():
    with tempfile.TemporaryDirectory() as tmp:
        exports = Path(tmp)

        # A clip name is free text; a file name isn't.
        assert safe_export_stem("Cue 1: 50/50") == "Cue 1-50-50"
        assert safe_export_stem("  spaced   out  ") == "spaced out"
        assert safe_export_stem("") == "clip"
        assert safe_export_stem("...") == "clip"
        assert safe_export_stem("NUL") == "clip"  # reserved device name
        assert len(safe_export_stem("x" * 300)) <= 80

        # Never clobber an export that's already there.
        assert unique_export_stem(exports, "show") == "show"
        (exports / "show.fseq").write_bytes(b"")
        assert unique_export_stem(exports, "show") == "show-2"
        (exports / "show-2.json").write_text("{}")
        assert unique_export_stem(exports, "show") == "show-3"

        print("OK: clip names are made file-safe and never overwrite an export")


def test_quick_export_rest_flow():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = build_test_app(root)

        with TestClient(app) as client:
            clip_id = make_clip(app, "Cue 1: 50/50")

            resp = client.post(
                f"/api/clips/{clip_id}/export",
                json={"channel_count": 1024, "step_ms": 25},
            )
            assert resp.status_code == 200, resp.text
            exp = resp.json()

            # Named after the clip, made file-safe.
            assert exp["name"] == "Cue 1-50-50"
            assert exp["channel_count"] == 1024
            assert exp["step_ms"] == 25
            assert exp["frame_count"] > 0

            written = Path(exp["path"])
            assert written.exists() and written.suffix == ".fseq"
            reader = FSEQReader(written)
            try:
                assert reader.channel_count == 1024
                assert reader.step_ms == 25
                # The recorded level survives the round trip, and the channels
                # past the clip's 512 are padded rather than garbage.
                frame = reader.read_frame(0)
                assert frame[0] == 128
                assert frame[700] == 0
            finally:
                reader.close()

            # It shows up in the same Exports list as a timeline export...
            names = [e["name"] for e in client.get("/api/timeline/exports").json()]
            assert "Cue 1-50-50" in names

            # ...and the timeline was never touched.
            assert client.get("/api/timeline").json()["placements"] == []

            # A second export of the same clip gets its own file.
            again = client.post(
                f"/api/clips/{clip_id}/export",
                json={"channel_count": 512, "step_ms": 25},
            ).json()
            assert again["name"] == "Cue 1-50-50-2"
            assert Path(again["path"]).exists()
            assert Path(exp["path"]).exists()  # the first survives

            # An explicit name wins over the clip's.
            named = client.post(
                f"/api/clips/{clip_id}/export",
                json={"channel_count": 512, "step_ms": 25, "name": "ship-this"},
            ).json()
            assert named["name"] == "ship-this"

            print("OK: a clip exports on its own, de-duplicated, timeline untouched")


def test_quick_export_seamless_loop_and_errors():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = build_test_app(root)

        with TestClient(app) as client:
            clip_id = make_clip(app, "ambient")

            # The seamless-loop setting applies to a clip export too.
            looped = client.post(
                f"/api/clips/{clip_id}/export",
                json={"channel_count": 512, "step_ms": 25, "loop_crossfade_ms": 40},
            )
            assert looped.status_code == 200, looped.text
            assert looped.json()["loop_crossfade_ms"] == 40

            assert client.post(
                "/api/clips/nope/export", json={"channel_count": 512, "step_ms": 25}
            ).status_code == 404

            for bad in (
                {"channel_count": 0, "step_ms": 25},
                {"channel_count": 512, "step_ms": 0},
                {"channel_count": 512, "step_ms": 25, "loop_crossfade_ms": -1},
            ):
                resp = client.post(f"/api/clips/{clip_id}/export", json=bad)
                assert resp.status_code == 400, f"{bad} -> {resp.status_code}"

            print("OK: loop crossfade carries over; bad input and missing clips are refused")


if __name__ == "__main__":
    test_naming_helpers()
    test_quick_export_rest_flow()
    test_quick_export_seamless_loop_and_errors()
    print("\nAll quick-export tests passed.")
