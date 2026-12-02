"""REST endpoints for app-level UI preferences (sticky field values).

The client PATCHes a field's value as soon as the user changes it and reads the
whole set back on load, so every remembered field is restored on a fresh start
and after New/Open. See prefs.py for why these live outside the project.
"""

from fastapi import APIRouter, Body, HTTPException, Request

from prefs import PrefsError

router = APIRouter(prefix="/api/prefs", tags=["prefs"])


@router.get("")
async def get_prefs(request: Request):
    return request.app.state.prefs.as_dict()


@router.patch("")
async def patch_prefs(request: Request, changes: dict = Body(default_factory=dict)):
    """Merge the given field values in. A null value forgets that field."""
    try:
        return request.app.state.prefs.update(changes)
    except PrefsError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"could not save preferences: {exc}")
