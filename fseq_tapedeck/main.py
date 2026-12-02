"""FastAPI app entry point; launches the FSEQ Tapedeck UI server."""

import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from api import routes_clips, routes_mixer, routes_prefs, routes_project, routes_recorder
from clip_store import ClipStore
from mixer import Timeline
from playback import PlaybackEngine
from prefs import Prefs
from recorder import Recorder

_FROZEN = getattr(sys, "frozen", False)


def _bundle_dir() -> Path:
    """Where the app's bundled, read-only assets (static/) live.

    In a PyInstaller build these are unpacked to sys._MEIPASS; when running
    from source they sit next to this file.
    """
    if _FROZEN:
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


def _data_dir() -> Path:
    """Where user-writable data (clips, exports, project.json) lives.

    In a PyInstaller build sys._MEIPASS is a throwaway temp dir, so writable
    data must go beside the .exe instead -- a ``data/`` folder the user can see,
    back up, and carry with the app. From source it stays in the package dir so
    dev behaviour is unchanged.
    """
    if _FROZEN:
        return Path(sys.executable).resolve().parent / "data"
    return Path(__file__).resolve().parent


BUNDLE_DIR = _bundle_dir()
DATA_DIR = _data_dir()
CLIPS_DIR = DATA_DIR / "clips"
EXPORTS_DIR = DATA_DIR / "exports"
STATIC_DIR = BUNDLE_DIR / "static"
PROJECT_FILE = DATA_DIR / "project.json"
# Sticky UI field values (console IP, channel counts, ...). Kept apart from
# project.json so New/Open never wipes the operator's rig settings.
PREFS_FILE = DATA_DIR / "prefs.json"

HOST = "127.0.0.1"
PORT = 7979


def create_app() -> FastAPI:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="FSEQ Tapedeck")

    app.state.clips_dir = CLIPS_DIR
    app.state.exports_dir = EXPORTS_DIR
    app.state.clip_store = ClipStore(CLIPS_DIR)
    app.state.recorder = Recorder(CLIPS_DIR)
    app.state.timeline = Timeline(PROJECT_FILE)
    app.state.playback_engine = PlaybackEngine()
    app.state.prefs = Prefs(PREFS_FILE)

    app.include_router(routes_recorder.router)
    app.include_router(routes_clips.router)
    app.include_router(routes_mixer.router)
    app.include_router(routes_project.router)
    app.include_router(routes_prefs.router)

    if STATIC_DIR.exists():
        # This is a locally-run tool that gets edited and re-launched often;
        # without this, browsers can go a long time (heuristic freshness
        # based on Last-Modified) before re-checking the UI files with the
        # server, silently serving a stale HTML/JS/CSS after an update.
        @app.middleware("http")
        async def no_cache_static(request, call_next):
            response = await call_next(request)
            if request.url.path == "/" or not request.url.path.startswith("/api"):
                response.headers["Cache-Control"] = "no-cache"
            return response

        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

    return app


app = create_app()


def _open_browser_when_ready() -> None:
    """Open the UI once the server is accepting connections.

    Only used in packaged builds, where the .exe *is* the whole app and there
    is no launcher script to open the browser. Polls the port so we don't race
    the server's startup, then hands off to the default browser.
    """
    import socket
    import time
    import webbrowser

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            if sock.connect_ex((HOST, PORT)) == 0:
                break
        time.sleep(0.2)
    webbrowser.open(f"http://{HOST}:{PORT}")


def main() -> None:
    if _FROZEN:
        import threading

        threading.Thread(target=_open_browser_when_ready, daemon=True).start()
    uvicorn.run(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
