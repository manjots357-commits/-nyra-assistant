"""
DaVinci Resolve integration boundary (Phase 9/10 episode workflow
foundation).

READ-ONLY / DETECTION-ONLY in this build: this module can tell you
whether Resolve automation is actually usable right now on this
machine, and nothing more -- it never creates, edits, imports media
into, or renders a timeline. Driving real edits is explicitly out of
scope here; the episode workflow's DAVINCI_EDIT_READY state (see
app/core/episodes.py) is something a human reaches by finishing prep
work, not an action this module performs.

Reuses DaVinci Resolve's OWN official scripting API
(DaVinciResolveScript.py, shipped with every Resolve installation under
...\\Support\\Developer\\Scripting\\Modules\\) rather than inventing a
second automation mechanism, per the project's own instruction to
inspect and reuse whatever real capability already exists on the
machine instead of building a parallel one.

That module in turn needs Resolve actually running AND "External
scripting using" set to Local (or Network) in Resolve's own
Preferences > System > General -- a setting only the user can change,
inside Resolve's own UI; this module never attempts to change it and
reports exactly which precondition is missing instead of a bare
failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

logger = get_logger("core.davinci")

# The standard Windows install location for Resolve's scripting API.
# DaVinciResolveScript.py itself already falls back to the standard
# fusionscript.dll path if RESOLVE_SCRIPT_LIB isn't set, so only the
# Modules directory (for `import DaVinciResolveScript` to find the .py
# file) needs locating here.
_DEFAULT_SCRIPT_API_DIR = r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"


def _script_modules_dir() -> Path:
    from app.core.config import settings

    api_dir = getattr(settings, "davinci_script_api", "") or _DEFAULT_SCRIPT_API_DIR
    return Path(api_dir) / "Modules"


def get_resolve_status() -> ProviderResult:
    """
    Attempts a real, read-only connection to a currently-running
    DaVinci Resolve instance via its own official scripting API. Never
    raises; always returns a ProviderResult explaining exactly what is
    and isn't available right now.
    """
    modules_dir = _script_modules_dir()
    if not (modules_dir / "DaVinciResolveScript.py").is_file():
        return ProviderResult(
            status="PROVIDER_NOT_CONFIGURED",
            message=(
                "DaVinci Resolve's scripting module was not found at "
                f"{modules_dir} -- Resolve may not be installed, or is "
                "installed to a non-standard location (set "
                "DAVINCI_SCRIPT_API in .env to override)."
            ),
        )

    module_dir_str = str(modules_dir)
    added_path = module_dir_str not in sys.path
    if added_path:
        sys.path.append(module_dir_str)
    try:
        import DaVinciResolveScript as dvr  # type: ignore
    except Exception as exc:
        return ProviderResult(
            status="PROVIDER_NOT_CONFIGURED",
            message=f"Could not load DaVinci Resolve's scripting module: {exc}",
        )
    finally:
        if added_path:
            try:
                sys.path.remove(module_dir_str)
            except ValueError:
                pass

    try:
        resolve = dvr.scriptapp("Resolve")
    except Exception as exc:
        return ProviderResult(
            status="ERROR",
            message=f"DaVinci Resolve scripting call failed: {exc}",
        )

    if resolve is None:
        return ProviderResult(
            status="PROVIDER_NOT_CONFIGURED",
            message=(
                "DaVinci Resolve's scripting module loaded, but no connection "
                "was made. Resolve must be running, with 'External scripting "
                "using' set to Local (or Network) in Preferences > System > "
                "General."
            ),
        )

    try:
        project_manager = resolve.GetProjectManager()
        project = project_manager.GetCurrentProject() if project_manager else None
        project_name = project.GetName() if project else None
    except Exception as exc:
        return ProviderResult(
            status="ERROR",
            message=f"Connected to Resolve, but reading project info failed: {exc}",
        )

    return ProviderResult(
        status="SUCCESS",
        message="Connected to DaVinci Resolve.",
        data={"current_project": project_name},
    )


def is_resolve_available() -> bool:
    return get_resolve_status().ok
