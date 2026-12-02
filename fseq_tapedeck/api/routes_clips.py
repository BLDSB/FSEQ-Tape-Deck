"""REST endpoints: rename, delete, get clip info, quick-export a clip."""

import asyncio
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from clip_store import ClipNotFoundError
from exports import (
    effective_exports_dir,
    safe_export_stem,
    unique_export_stem,
    write_export,
)
from fpp import FPPUploadError, upload_sequence
from loop import LOOP_MODES, make_loop_clip
from mixer import ClipPlacement

router = APIRouter(prefix="/api/clips", tags=["clips"])


class RenameClipRequest(BaseModel):
    name: str


class LoopClipRequest(BaseModel):
    name: str
    mode: str
    crossfade_ms: int = 1000


class ExportClipRequest(BaseModel):
    channel_count: int
    step_ms: int
    # > 0 dissolves the clip's tail back over its head, as for a timeline
    # export, so a player that restarts the file wraps with no visible jump.
    loop_crossfade_ms: int = 0
    # Defaults to the clip's own name, made safe and de-duplicated.
    name: Optional[str] = None
    # Same two destinations the timeline export offers; see routes_mixer.
    destination: Literal["disk", "fpp"] = "disk"
    fpp_host: Optional[str] = None


@router.get("")
async def list_clips(request: Request):
    return request.app.state.clip_store.list_clips()


@router.get("/{clip_id}")
async def get_clip(clip_id: str, request: Request):
    try:
        return request.app.state.clip_store.get_clip(clip_id)
    except ClipNotFoundError:
        raise HTTPException(status_code=404, detail=f"no clip with id {clip_id!r}")


@router.patch("/{clip_id}")
async def rename_clip(clip_id: str, body: RenameClipRequest, request: Request):
    try:
        return request.app.state.clip_store.rename_clip(clip_id, body.name)
    except ClipNotFoundError:
        raise HTTPException(status_code=404, detail=f"no clip with id {clip_id!r}")


@router.post("/{clip_id}/loop")
async def loop_clip(clip_id: str, body: LoopClipRequest, request: Request):
    """Build a new, seamless looping clip from an existing recording. The source
    clip is left untouched; the loop lands in the library as its own clip."""
    clip_store = request.app.state.clip_store
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="a name is required")
    if body.mode not in LOOP_MODES:
        raise HTTPException(
            status_code=400, detail=f"mode must be one of: {', '.join(LOOP_MODES)}"
        )
    try:
        return make_loop_clip(
            clip_store,
            clip_id,
            name=name,
            mode=body.mode,
            crossfade_ms=body.crossfade_ms,
        )
    except ClipNotFoundError:
        raise HTTPException(status_code=404, detail=f"no clip with id {clip_id!r}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{clip_id}/export")
async def export_clip(clip_id: str, body: ExportClipRequest, request: Request):
    """Export one recording straight to its own .fseq, without it ever going on
    the timeline -- the record-it-and-ship-it case.

    The clip is rendered as a single placement at t=0, through the same
    renderer a full mix uses, so the channel count, step time, blackout
    trimming and optional loop crossfade all behave exactly as they do for a
    timeline export. The file lands in the same exports folder with the same
    sidecar, so it shows up in the Exports list alongside everything else.
    """
    clip_store = request.app.state.clip_store
    try:
        clip = clip_store.get_clip(clip_id)
        clip_path = clip_store.get_clip_path(clip_id)
    except ClipNotFoundError:
        raise HTTPException(status_code=404, detail=f"no clip with id {clip_id!r}")

    if body.channel_count < 1:
        raise HTTPException(status_code=400, detail="channel_count must be at least 1")
    if body.step_ms < 1:
        raise HTTPException(status_code=400, detail="step_ms must be at least 1")
    if body.loop_crossfade_ms < 0:
        raise HTTPException(status_code=400, detail="loop_crossfade_ms cannot be negative")

    exports_dir = effective_exports_dir(request.app)
    exports_dir.mkdir(parents=True, exist_ok=True)
    requested = body.name.strip() if body.name else ""
    stem = unique_export_stem(
        exports_dir, safe_export_stem(requested or clip.get("name") or "clip")
    )

    try:
        export_meta = write_export(
            exports_dir=exports_dir,
            name=stem,
            placements=[ClipPlacement(clip_id=clip_id, start_ms=0)],
            clip_paths={clip_id: clip_path},
            channel_count=body.channel_count,
            step_ms=body.step_ms,
            loop_crossfade_ms=body.loop_crossfade_ms,
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"could not export the clip: {exc}")

    if body.destination == "fpp":
        # As for the timeline export: the file is already on disk, so a failed
        # upload is reported alongside a successful export, not as an error.
        try:
            export_meta["upload"] = {
                "ok": True,
                **await asyncio.to_thread(
                    upload_sequence, body.fpp_host or "", Path(export_meta["path"])
                ),
            }
        except FPPUploadError as exc:
            export_meta["upload"] = {"ok": False, "error": str(exc)}

    return export_meta


@router.delete("/{clip_id}")
async def delete_clip(clip_id: str, request: Request):
    try:
        request.app.state.clip_store.delete_clip(clip_id)
    except ClipNotFoundError:
        raise HTTPException(status_code=404, detail=f"no clip with id {clip_id!r}")
    return {"deleted": clip_id}
