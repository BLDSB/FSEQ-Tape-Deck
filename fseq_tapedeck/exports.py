"""Shared export plumbing: where an export goes, what it gets called, and the
sidecar that describes it.

Two things produce exports -- the timeline mix and a single clip's quick export
-- and both land in the same folder, carry the same sidecar, and show up in the
same Exports list. So the folder resolution, the file naming and the metadata
live here instead of being written twice.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Union

from mixer import render_timeline

# Anything Windows refuses in a file name, plus control characters. Quick
# export never asks for a name, so a clip called "Cue 1: 50/50" has to be made
# safe rather than rejected.
_UNSAFE_CHARS = re.compile(r'[<>:"/\|?*\x00-\x1f]')

# Reserved DOS device names are still reserved with an extension on them.
_RESERVED_STEMS = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)
}

MAX_STEM_LEN = 80


def effective_exports_dir(app) -> Path:
    """The folder exports are written to and listed from: the user-chosen
    directory if set (persisted in project.json), else the app default."""
    configured = app.state.timeline.settings.get("export_dir")
    if configured:
        return Path(configured)
    return app.state.exports_dir


def safe_export_stem(raw: str, fallback: str = "clip") -> str:
    """Turn a display name into a file name stem the OS will accept.

    Substituting each bad character one-for-one leaves debris -- "Cue 1: 50/50"
    would become "Cue 1- 50-50" -- so runs of dashes and the space around them
    collapse to a single dash.
    """
    stem = _UNSAFE_CHARS.sub("-", raw or "")
    stem = re.sub(r"\s+", " ", stem)
    stem = re.sub(r"\s*-+\s*", "-", stem).strip(" .-")
    if not stem or stem.upper() in _RESERVED_STEMS:
        return fallback
    return stem[:MAX_STEM_LEN].strip(" .-") or fallback


def unique_export_stem(exports_dir: Path, stem: str) -> str:
    """``stem``, or the first ``stem-2`` / ``stem-3`` / ... that is free.

    Quick export is one click with no name prompt, so it must never silently
    overwrite an export the user already made.
    """
    candidate = stem
    n = 1
    while (exports_dir / f"{candidate}.fseq").exists() or (exports_dir / f"{candidate}.json").exists():
        n += 1
        candidate = f"{stem}-{n}"
    return candidate


def write_export(
    exports_dir: Path,
    name: str,
    placements: List,
    clip_paths: Dict[str, Union[str, Path]],
    channel_count: int,
    step_ms: int,
    loop_crossfade_ms: int = 0,
) -> dict:
    """Render ``placements`` to ``{name}.fseq`` in ``exports_dir`` and write the
    ``{name}.json`` sidecar the Exports list reads. Returns the sidecar."""
    exports_dir.mkdir(parents=True, exist_ok=True)
    output_path = exports_dir / f"{name}.fseq"

    result = render_timeline(
        placements=placements,
        clip_paths=clip_paths,
        channel_count=channel_count,
        step_ms=step_ms,
        output_path=output_path,
        loop_crossfade_ms=loop_crossfade_ms,
    )
    info, report = result.info, result.report

    meta = {
        "name": name,
        "path": str(output_path),
        "channel_count": info.channel_count,
        "frame_count": info.frame_count,
        "step_ms": info.step_ms,
        "duration_seconds": info.duration_seconds,
        "created_at": datetime.now(timezone.utc).isoformat(),
        # What the exporter did to make the file loop cleanly, so the UI can
        # say so rather than silently changing the show's length.
        "lead_trimmed_ms": report.lead_trimmed_ms,
        "tail_trimmed_ms": report.tail_trimmed_ms,
        "loop_crossfade_ms": report.loop_crossfade_ms,
        "blackout_gaps": [list(g) for g in report.blackout_gaps],
    }
    (exports_dir / f"{name}.json").write_text(json.dumps(meta, indent=2))
    return meta
