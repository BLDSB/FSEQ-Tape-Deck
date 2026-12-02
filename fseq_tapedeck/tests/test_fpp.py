"""Uploading an export to an FPP controller, against a stub that speaks FPP's
two-step contract (POST /jqupload.php, then POST /api/file/move/<name>).

Run directly: python tests/test_fpp.py
"""

import json
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import main
from fpp import FPPUploadError, split_host, upload_sequence


class StubFPP:
    """A stand-in controller. Records what it was sent and answers the way the
    real FPP does -- including answering HTTP 200 when it refuses a file."""

    def __init__(self, upload_body=None, move_body=None, direct=True, direct_body=None):
        self.uploads = []   # (filename, field_name, payload) from jqupload
        self.direct = []    # (filename, payload) from POST /api/file/sequences
        self.moves = []     # filename
        self._upload_body = upload_body
        self._move_body = move_body
        self._direct = direct            # False = an FPP too old for the route
        self._direct_body = direct_body
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, payload):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                # The move step is a GET: POST is claimed by the raw-upload
                # route on real FPP, which is the bug this guards against.
                if self.path.startswith("/api/file/move/"):
                    name = unquote(self.path[len("/api/file/move/"):])
                    stub.moves.append(name)
                    return self._reply(stub._move_body or {"status": "OK"})
                self.send_error(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)

                if self.path.startswith("/api/file/sequences/"):
                    if not stub._direct:
                        return self.send_error(404)
                    name = unquote(self.path[len("/api/file/sequences/"):])
                    stub.direct.append((name, raw))
                    if stub._direct_body is not None:
                        return self._reply(stub._direct_body)
                    return self._reply({
                        "status": "OK", "file": name, "dir": "sequences",
                        "written": str(len(raw)), "size": str(len(raw)), "offset": 0,
                    })

                if self.path == "/jqupload.php":
                    field, filename, payload = _parse_multipart(
                        raw, self.headers.get("Content-Type", "")
                    )
                    stub.uploads.append((filename, field, payload))
                    if stub._upload_body is not None:
                        return self._reply(stub._upload_body)
                    return self._reply([filename])

                # A POST here is what real FPP mis-routes; answer the way it
                # does so a regression is caught rather than silently working.
                if self.path.startswith("/api/file/move/"):
                    return self._reply({
                        "status": "Invalid Directory", "dir": "move", "written": 0,
                    })

                self.send_error(404)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self):
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _parse_multipart(raw: bytes, content_type: str):
    """Just enough multipart parsing to assert on what the client actually
    put on the wire."""
    boundary = content_type.split("boundary=", 1)[1].encode()
    part = raw.split(b"--" + boundary + b"\r\n", 1)[1]
    head, _, rest = part.partition(b"\r\n\r\n")
    payload = rest.rsplit(b"\r\n--" + boundary + b"--\r\n", 1)[0]
    disposition = head.decode().splitlines()[0]
    field = disposition.split('name="', 1)[1].split('"', 1)[0]
    filename = disposition.split('filename="', 1)[1].split('"', 1)[0]
    return field, filename, payload


def test_split_host():
    assert split_host("192.168.1.50") == ("192.168.1.50", 80)
    assert split_host("  192.168.1.50  ") == ("192.168.1.50", 80)
    assert split_host("192.168.1.50:8080") == ("192.168.1.50", 8080)
    assert split_host("http://192.168.1.50/") == ("192.168.1.50", 80)
    assert split_host("http://fpp.local:81") == ("fpp.local", 81)
    assert split_host("[::1]:8080") == ("[::1]", 8080)

    for bad in ("", "   ", "192.168.1.50/sequences", "https://192.168.1.50",
                "192.168.1.50:0", "192.168.1.50:notaport", "two words"):
        try:
            split_host(bad)
        except FPPUploadError:
            pass
        else:
            raise AssertionError(f"should have been rejected: {bad!r}")

    print("OK: what the user types is parsed into host/port, junk refused")


def test_upload_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        seq = Path(tmp) / "show final.fseq"
        payload = bytes(range(256)) * 900  # ~230KB, so it spans write chunks
        seq.write_bytes(payload)

        # Current FPP: one request straight into sequences/.
        with StubFPP() as fpp:
            result = upload_sequence(fpp.host, seq)
            assert result["method"] == "direct"
            assert len(fpp.direct) == 1
            name, sent = fpp.direct[0]
            assert name == "show final.fseq"
            assert sent == payload, "the uploaded bytes must match the file exactly"
            assert fpp.uploads == [] and fpp.moves == [], "no need for the legacy path"
            assert result["file"] == "show final.fseq"
            assert result["bytes"] == len(payload)
            assert result["host"] == fpp.host

        # An FPP without that route falls back to jqupload + GET move.
        with StubFPP(direct=False) as fpp:
            result = upload_sequence(fpp.host, seq)
            assert result["method"] == "legacy"
            assert len(fpp.uploads) == 1
            filename, field, sent = fpp.uploads[0]
            assert field == "myfile"
            assert filename == "show final.fseq"
            assert sent == payload
            assert fpp.moves == ["show final.fseq"]

        print("OK: direct upload when available, jqupload + GET move when not")


def test_upload_failures_are_reported():
    with tempfile.TemporaryDirectory() as tmp:
        seq = Path(tmp) / "show.fseq"
        seq.write_bytes(b"\x00" * 64)

        # FPP answers 200 with an error object rather than an error status.
        with StubFPP(direct=False,
                     upload_body=[{"jquery-upload-file-error": "File type not allowed"}]) as fpp:
            try:
                upload_sequence(fpp.host, seq)
            except FPPUploadError as exc:
                assert "File type not allowed" in str(exc)
            else:
                raise AssertionError("a refused upload must raise")
            assert fpp.moves == [], "nothing should be filed after a refused upload"

        # The move step fails the same way: 200, with the news in the body.
        with StubFPP(direct=False,
                     move_body={"status": "ERROR: Couldn't move sequence file"}) as fpp:
            try:
                upload_sequence(fpp.host, seq)
            except FPPUploadError as exc:
                assert "Couldn't move sequence file" in str(exc)
            else:
                raise AssertionError("a failed move must raise")

        # The controller says it wrote fewer bytes than were sent.
        with StubFPP(direct_body={"status": "OK", "written": "1", "size": "64"}) as fpp:
            try:
                upload_sequence(fpp.host, seq)
            except FPPUploadError as exc:
                assert "cut short" in str(exc)
            else:
                raise AssertionError("a short write must raise")

        # Nothing listening at all.
        try:
            upload_sequence("127.0.0.1:9", seq)
        except FPPUploadError as exc:
            assert "127.0.0.1:9" in str(exc)
        else:
            raise AssertionError("an unreachable controller must raise")

        # A file that was never rendered.
        try:
            upload_sequence("127.0.0.1:80", Path(tmp) / "nope.fseq")
        except FPPUploadError as exc:
            assert "nope.fseq" in str(exc)
        else:
            raise AssertionError("a missing file must raise")

        print("OK: HTTP-200 failures, dead hosts and missing files all surface")


def build_test_app(root: Path):
    main.CLIPS_DIR = root / "clips"
    main.EXPORTS_DIR = root / "exports"
    main.PROJECT_FILE = root / "project.json"
    main.PREFS_FILE = root / "prefs.json"
    return main.create_app()


def test_export_to_fpp_over_rest():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = build_test_app(root)

        with TestClient(app) as client:
            client.post("/api/record/start",
                        json={"name": "cue", "universes": [1], "step_ms": 20, "protocol": "sacn"})
            app.state.recorder._buffer.update(1, bytes([200] * 512))
            time.sleep(0.15)
            clip_id = client.post("/api/record/stop").json()["clip_id"]
            client.post("/api/timeline/placements", json={"clip_id": clip_id, "start_ms": 0})

            with StubFPP() as fpp:
                resp = client.post("/api/timeline/export", json={
                    "name": "to-the-rig",
                    "channel_count": 512,
                    "step_ms": 25,
                    "destination": "fpp",
                    "fpp_host": fpp.host,
                })
                assert resp.status_code == 200, resp.text
                exp = resp.json()
                assert exp["upload"]["ok"] is True
                assert exp["upload"]["host"] == fpp.host
                assert fpp.direct[0][0] == "to-the-rig.fseq"

            # The local copy is kept, so the export is re-sendable.
            assert Path(exp["path"]).exists()

            # A dead controller is an upload failure, NOT an export failure:
            # the render must still be on disk and listed.
            resp = client.post("/api/timeline/export", json={
                "name": "no-controller",
                "channel_count": 512,
                "step_ms": 25,
                "destination": "fpp",
                "fpp_host": "127.0.0.1:9",
            })
            assert resp.status_code == 200, resp.text
            failed = resp.json()
            assert failed["upload"]["ok"] is False
            assert "127.0.0.1:9" in failed["upload"]["error"]
            assert Path(failed["path"]).exists()
            names = [e["name"] for e in client.get("/api/timeline/exports").json()]
            assert "no-controller" in names

            # Saving to disk is untouched and reports no upload at all.
            plain = client.post("/api/timeline/export", json={
                "name": "disk-only", "channel_count": 512, "step_ms": 25,
            }).json()
            assert "upload" not in plain

            # A single clip takes the same route, through the same dialog.
            with StubFPP() as fpp:
                clip = client.post(f"/api/clips/{clip_id}/export", json={
                    "name": "just-the-clip",
                    "channel_count": 512,
                    "step_ms": 25,
                    "destination": "fpp",
                    "fpp_host": fpp.host,
                })
                assert clip.status_code == 200, clip.text
                assert clip.json()["upload"]["ok"] is True
                assert fpp.direct[0][0] == "just-the-clip.fseq"

            # ...and a clip export to a dead controller behaves the same way.
            dead = client.post(f"/api/clips/{clip_id}/export", json={
                "name": "clip-no-controller",
                "channel_count": 512,
                "step_ms": 25,
                "destination": "fpp",
                "fpp_host": "127.0.0.1:9",
            }).json()
            assert dead["upload"]["ok"] is False
            assert Path(dead["path"]).exists()

            print("OK: timeline and clip exports both upload; failures keep the file")


if __name__ == "__main__":
    test_split_host()
    test_upload_round_trip()
    test_upload_failures_are_reported()
    test_export_to_fpp_over_rest()
    print("\nAll FPP upload tests passed.")
