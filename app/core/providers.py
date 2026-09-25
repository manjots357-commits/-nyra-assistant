"""
Shared result type for every external "provider" boundary in CYBER AI
(YouTube, social platforms, DaVinci Resolve, and any future image/video
generation provider) -- one honest, fixed vocabulary for "what
happened", so callers and tests never have to special-case each
integration's own status strings, and so "did this actually work" is
never left ambiguous.

Every provider boundary in the app reports exactly one of these:

- PROVIDER_NOT_CONFIGURED -- no credentials/setup present at all.
- NOT_IMPLEMENTED         -- configured (or not applicable), but no
                              real adapter exists in this build yet.
- CONFIRM_REQUIRED        -- this action needs the Phase 12
                              confirmation UI, which doesn't exist yet,
                              so it was refused rather than run.
- SUCCESS / ERROR         -- a real adapter actually ran, and this is
                              what happened.

Never PROVIDER_NOT_CONFIGURED *and* success in the same breath, and
never a silently-swallowed exception standing in for one of these --
see each provider module's own docstring for how it guarantees that.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PROVIDER_STATUSES = (
    "PROVIDER_NOT_CONFIGURED",
    "NOT_IMPLEMENTED",
    "CONFIRM_REQUIRED",
    "SUCCESS",
    "ERROR",
)


@dataclass
class ProviderResult:
    status: str
    message: str
    data: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in PROVIDER_STATUSES:
            raise ValueError(
                f"Unknown provider status {self.status!r}; must be one of {PROVIDER_STATUSES}."
            )

    @property
    def ok(self) -> bool:
        return self.status == "SUCCESS"
