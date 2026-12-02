"""Upload a rendered .fseq straight to an FPP (Falcon Player) controller.

Two ways in, tried in that order:

  1. POST /api/file/sequences/<name> with the raw file as the body. One
     request, straight into the sequences folder, and the reply reports how
     many bytes it wrote. This is the path on current FPP (verified against
     9.5.3).
  2. POST /jqupload.php (multipart, field "myfile"), then
     GET /api/file/move/<name>. The file lands in <media>/upload/ first and
     the move files it by extension. This is what xLights has used for years,
     so it covers players too old for (1).

The move step has to be a GET. FPP also routes POST /api/file/:dir/:name to
its raw-upload handler, and on 9.5.3 that route wins -- a POST to
/api/file/move/x.fseq is read as "write file x.fseq into a directory called
move" and comes back {"status":"Invalid Directory"}. The GET form is the one
that moves a file.

Nothing here can trust an HTTP status: every one of these endpoints answers
200 whatever happened, so the JSON body is the only real result. jqupload
returns a list of stored names, or an object carrying
"jquery-upload-file-error"; the others return {"status": "OK"} or a status
describing the failure.

No third-party HTTP client: one file upload over http.client keeps the
dependency list and the frozen build as they are, and lets the body stream off
disk instead of being held in memory, which matters for a long show.
"""

import http.client
import json
import socket
import uuid
from pathlib import Path
from typing import Tuple
from urllib.parse import quote, urlparse

UPLOAD_PATH = "/jqupload.php"
MOVE_PATH = "/api/file/move/"
DIRECT_PATH = "/api/file/sequences/"
UPLOAD_FIELD = "myfile"

# Per-socket-operation, not for the whole transfer, so a slow upload is fine as
# long as bytes keep moving.
DEFAULT_TIMEOUT = 60.0
_CHUNK = 256 * 1024


class FPPUploadError(RuntimeError):
    """The controller could not be reached, or refused the file."""


def split_host(raw: str) -> Tuple[str, int]:
    """Turn what the user typed into (host, port).

    Accepts "10.0.0.5", "10.0.0.5:8080", "http://10.0.0.5/" and a hostname.
    """
    host = (raw or "").strip()
    if not host:
        raise FPPUploadError("enter the controller's IP address first")

    if "://" in host:
        parsed = urlparse(host)
        if parsed.scheme != "http":
            raise FPPUploadError("only http:// addresses are supported")
        host = parsed.netloc
        if parsed.path.strip("/"):
            raise FPPUploadError("enter just the address, with no path after it")

    host = host.strip("/")
    if "/" in host:
        raise FPPUploadError("enter just the address, with no path after it")
    if not host:
        raise FPPUploadError("enter the controller's IP address first")

    # [::1]:80 -- bracketed IPv6, with or without a port.
    if host.startswith("["):
        closing = host.find("]")
        if closing < 0:
            raise FPPUploadError(f"{raw!r} is not a valid address")
        literal, rest = host[: closing + 1], host[closing + 1 :]
        if not rest:
            return literal, 80
        if not rest.startswith(":"):
            raise FPPUploadError(f"{raw!r} is not a valid address")
        return literal, _port(rest[1:], raw)

    if host.count(":") == 1:
        name, _, port = host.partition(":")
        if not name:
            raise FPPUploadError(f"{raw!r} is not a valid address")
        return name, _port(port, raw)
    if host.count(":") > 1:
        # A bare IPv6 literal; http.client needs it bracketed.
        return f"[{host}]", 80

    if " " in host:
        raise FPPUploadError(f"{raw!r} is not a valid address")
    return host, 80


def _port(raw_port: str, raw: str) -> int:
    if not raw_port.isdigit() or not (1 <= int(raw_port) <= 65535):
        raise FPPUploadError(f"{raw!r} does not have a valid port")
    return int(raw_port)


def _connect(host: str, port: int, timeout: float) -> http.client.HTTPConnection:
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _friendly(host: str, port: int, exc: Exception) -> FPPUploadError:
    where = host if port == 80 else f"{host}:{port}"
    if isinstance(exc, socket.gaierror):
        return FPPUploadError(f"could not find {where} on the network")
    if isinstance(exc, (ConnectionRefusedError, ConnectionResetError)):
        return FPPUploadError(f"{where} refused the connection -- is FPP running on it?")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return FPPUploadError(f"{where} did not respond in time")
    return FPPUploadError(f"could not reach {where}: {exc}")


def _post_file(host: str, port: int, path: Path, timeout: float) -> bytes:
    """Step 1: multipart POST, streamed off disk."""
    boundary = f"----FSEQTapedeck{uuid.uuid4().hex}"
    # The name is ours (an export stem), but never let a quote or newline break
    # out of the Content-Disposition header.
    filename = path.name.replace('"', "").replace("\r", "").replace("\n", "")
    prologue = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{UPLOAD_FIELD}"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    epilogue = f"\r\n--{boundary}--\r\n".encode("utf-8")
    size = path.stat().st_size

    conn = _connect(host, port, timeout)
    try:
        conn.putrequest("POST", UPLOAD_PATH)
        conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        conn.putheader("Content-Length", str(len(prologue) + size + len(epilogue)))
        conn.putheader("Connection", "close")
        conn.endheaders()

        conn.send(prologue)
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_CHUNK)
                if not chunk:
                    break
                conn.send(chunk)
        conn.send(epilogue)

        response = conn.getresponse()
        body = response.read()
        if response.status != 200:
            raise FPPUploadError(
                f"the controller answered {response.status} {response.reason} to the upload"
            )
        return body
    except FPPUploadError:
        raise
    except OSError as exc:
        raise _friendly(host, port, exc) from exc
    finally:
        conn.close()


def _put_direct(host: str, port: int, path: Path, timeout: float) -> bool:
    """Try the one-request upload. Returns False (having changed nothing) if
    this FPP is too old to have the route, so the caller can fall back."""
    conn = _connect(host, port, timeout)
    size = path.stat().st_size
    try:
        conn.putrequest("POST", DIRECT_PATH + quote(path.name, safe=""))
        conn.putheader("Content-Type", "application/octet-stream")
        conn.putheader("Content-Length", str(size))
        conn.putheader("Connection", "close")
        conn.endheaders()
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_CHUNK)
                if not chunk:
                    break
                conn.send(chunk)

        response = conn.getresponse()
        body = response.read().decode("utf-8", "replace").strip()
        if response.status in (404, 405):
            return False
        if response.status != 200:
            raise FPPUploadError(
                f"the controller answered {response.status} {response.reason} to the upload"
            )
    except FPPUploadError:
        raise
    except OSError as exc:
        raise _friendly(host, port, exc) from exc
    finally:
        conn.close()

    try:
        parsed = json.loads(body)
        status = parsed.get("status", "")
    except (ValueError, AttributeError):
        # Not this API after all -- let the legacy path have a go.
        return False
    if status != "OK":
        raise FPPUploadError(f"the controller refused the file: {status}")

    # It reports what it wrote; a short write means a truncated sequence.
    written = parsed.get("written")
    if written is not None and int(written) != size:
        raise FPPUploadError(
            f"only {written} of {size} bytes arrived -- the upload was cut short"
        )
    return True


def _check_upload_body(body: bytes, filename: str) -> None:
    """jqupload answers 200 whatever happens, so the body is the real result."""
    text = body.decode("utf-8", "replace").strip()
    if not text:
        raise FPPUploadError(
            "the controller accepted the connection but stored nothing -- "
            "it may not be running FPP"
        )
    try:
        parsed = json.loads(text)
    except ValueError:
        raise FPPUploadError(f"unexpected answer from the controller: {text[:200]}")

    entries = parsed if isinstance(parsed, list) else [parsed]
    for entry in entries:
        if isinstance(entry, dict):
            message = entry.get("jquery-upload-file-error") or entry.get("error")
            if message:
                raise FPPUploadError(f"the controller refused the file: {message}")
    if not entries:
        raise FPPUploadError(f"the controller did not store {filename}")


def _move_into_place(host: str, port: int, filename: str, timeout: float) -> None:
    """Legacy step 2: out of upload/ and into sequences/, by extension.

    GET, not POST -- see the module docstring: POST /api/file/move/<name> is
    claimed by the raw-upload route and fails with "Invalid Directory".
    """
    conn = _connect(host, port, timeout)
    try:
        conn.request(
            "GET",
            MOVE_PATH + quote(filename, safe=""),
            headers={"Connection": "close"},
        )
        response = conn.getresponse()
        body = response.read().decode("utf-8", "replace").strip()
        if response.status != 200:
            raise FPPUploadError(
                f"the controller answered {response.status} {response.reason} "
                f"when filing the sequence"
            )
    except FPPUploadError:
        raise
    except OSError as exc:
        raise _friendly(host, port, exc) from exc
    finally:
        conn.close()

    try:
        status = json.loads(body).get("status", "")
    except (ValueError, AttributeError):
        raise FPPUploadError(f"unexpected answer when filing the sequence: {body[:200]}")
    if status != "OK":
        raise FPPUploadError(
            f"the controller could not file the sequence: {status or 'no status returned'}"
        )


def upload_sequence(raw_host: str, fseq_path: Path, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Send ``fseq_path`` to an FPP controller and file it under sequences/.

    Returns a small summary for the UI. Raises FPPUploadError with a message
    worth showing the user for anything that goes wrong.
    """
    fseq_path = Path(fseq_path)
    if not fseq_path.exists():
        raise FPPUploadError(f"{fseq_path.name} is not there to upload")

    host, port = split_host(raw_host)

    if _put_direct(host, port, fseq_path, timeout):
        method = "direct"
    else:
        body = _post_file(host, port, fseq_path, timeout)
        _check_upload_body(body, fseq_path.name)
        _move_into_place(host, port, fseq_path.name, timeout)
        method = "legacy"

    return {
        "host": host if port == 80 else f"{host}:{port}",
        "file": fseq_path.name,
        "bytes": fseq_path.stat().st_size,
        "method": method,
    }
