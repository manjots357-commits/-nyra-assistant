"""
Phase 4/5 command registry — the explicit, allowlisted set of things a
voice command can trigger.

This is deliberately NOT a general-purpose interpreter. Every command
here is a fixed, named Python function with a declared permission level
from app.security.permissions, matched against the transcript by a
fixed regular expression. There is no code path from voice input to a
shell, PowerShell, or `os.system` call anywhere in this file — unmatched
speech gets a "didn't understand" response (see app/ai/orchestrator.py),
never gets executed as anything. Every actual OS action goes through
app/windows/launcher.py's narrow, allowlisted functions.

To add a new voice command: write a small `_handle_...` function, add a
`Command(...)` entry to COMMAND_REGISTRY. Nothing else in the pipeline
needs to change.

Natural-language tolerance (post-Phase-5 reliability patch): normalize()
strips a small, fixed set of politeness filler phrases ("please", "can
you", "could you", ...) and turns stray punctuation into spaces instead
of deleting it (so "open,chrome" doesn't glue into "openchrome"). The
"open X" commands additionally accept "launch"/"start" as interchangeable
trigger verbs, plus an optional "up" ("open up Chrome"). None of this
loosens WHAT can be matched — every pattern still requires the exact,
fixed target word(s) (chrome, notepad, vscode, ...) from
APP_ALLOWLIST/the registry; it only loosens HOW that target may be
phrased around. There is no fuzzy/typo matching of app names or targets
here, and no LLM in this path -- an unrecognized transcript still falls
through to "didn't understand" exactly as before.

Browser automation (Phase 6): a small, fixed set of commands drives
CYBER AI's OWN automated browser session (app/browser/manager.py,
Playwright-backed) -- a separate, headless-by-default Chromium
instance, NOT the user's normal visible browser ("open Chrome"/"open
<url>" above are unchanged and still just open the OS's default
browser). "go to X"/"navigate to X" and "search for X" are the only
ways voice input can make the automated browser visit anywhere, and
both are resolved through app/browser/tools.py's fixed allowlist
(resolve_allowed_url()) or fixed search endpoint (build_search_url())
before anything is navigated to -- an unlisted site/domain raises a
clear spoken error instead of navigating. There is no click, type, or
form-submit command anywhere in this registry, and no code path to
`page.evaluate()`/arbitrary JavaScript.

File management (Phase 7): a small, fixed set of commands create a
file/folder, list a folder, read a text file back, or move a file --
all confined to a small allowlist of approved folders (Desktop,
Documents, Downloads, plus anything added via FILE_APPROVED_FOLDERS in
.env), resolved through app/files/tools.py's fixed gate
(resolve_safe_path()) before any filesystem call is made. There is NO
delete command anywhere in this registry -- "delete_file" stays
CONFIRM_REQUIRED in app/security/permissions.py and unimplemented until
Phase 12 wires up real confirmation enforcement, and create/move both
refuse to overwrite an existing destination, so nothing existing can be
silently clobbered either. Trigger words ("create", "list", "move",
plus "file"/"folder") don't overlap any command above or the Phase 6
browser commands below, so none of that existing matching behavior
changes.

Coding assistant (Phase 8): a small, fixed set of commands open a
project in VS Code, check/pull its git status, or run its own
already-declared test/build script -- all confined to a single approved
root (PROJECTS_ROOT via app/automation/tools.py::resolve_project_path())
the exact same way Phase 7's file commands are confined to their
approved folders. There is NO git add/commit/push command anywhere in
this registry -- those three stay CONFIRM_REQUIRED in
app/security/permissions.py and unimplemented until Phase 12 wires up
real confirmation enforcement, exactly like Phase 7's delete_file. git
pull refuses on a dirty working tree instead of risking a merge
clobbering local changes. Trigger words ("open project", "git status",
"git pull", "run tests", "run the build") don't overlap any command
above (in particular "git status" is a different literal phrase from
"system status"/"battery status"), so none of that existing matching
behavior changes.

CYBER SINGH EPISODES workflow (Phase 9/10): a small, fixed set of
commands track an episode's local production status and prepare (never
publish) its YouTube/social packaging -- app/core/episodes.py's shared
Episode/EpisodeState model, app/youtube/tools.py, and
app/social/tools.py. Every one of these commands is SAFE: local
validation, status reporting, and draft/metadata preparation only --
no network call, no credentials touched, and no command anywhere
uploads, publishes, or deletes anything. Those actions
(youtube_upload/publish/delete, social_publish/delete) exist as real,
tested functions with a real provider boundary, but are CONFIRM_REQUIRED
or HIGH_RISK in app/security/permissions.py and are NEVER referenced by
any Command here -- unreachable by voice until Phase 12 wires up real
confirmation enforcement, exactly like Phase 7's delete_file and Phase
8's git_add/git_commit/git_push. Trigger words ("prepare", "episode",
"youtube upload for", "social posts for") don't overlap any command
above, so none of that existing matching behavior changes.

Permission enforcement (Phase 12): CONFIRM_REQUIRED/HIGH_RISK commands
no longer silently run -- app/ai/orchestrator.py::execute_command()
gates them before ever calling this file's handlers (see that module).
confirm_yes/confirm_no below resolve whatever confirmation is currently
pending, via app.ai.orchestrator.resolve_pending_confirmation() --
imported lazily inside each handler, matching the lazy-import pattern
used throughout this project (also sidesteps orchestrator.py already
importing from this module at load time). Their patterns are fully
anchored (`^...$`), matching ONLY a bare "yes"/"confirm"/"do it"/
"go ahead" or "no"/"cancel"/"never mind" and nothing else in the same
utterance -- "no wait, open chrome instead" does NOT match confirm_no,
so a real sentence that merely contains the word "no" can never
misfire a cancellation. As of this patch, NOTHING in COMMAND_REGISTRY
is CONFIRM_REQUIRED/HIGH_RISK, so confirm_yes/confirm_no have nothing
to resolve through real voice use yet -- see
app/security/confirmation.py's module docstring.

Local memory (Phase 11): a small, fixed set of commands remember/recall/
forget/list simple key-value facts in CYBER AI's own local database
(app/memory/tools.py) -- "remember X is Y", "what do you remember about
X", "forget X", "what do you remember". No network call, and
remember()/forget() both refuse anything that looks like a credential
(see that module's docstring). forget() genuinely deletes one named
fact -- unlike every other deletion in this project, that's wired to
voice, because it only ever touches CYBER AI's own local preference
store, not a real file or an external account; wiping ALL memory in one
shot (clear_all_memory()) is the bulk/high-blast-radius equivalent and
stays CONFIRM_REQUIRED and unwired instead, same as everything else
irreversible here. Trigger words ("remember", "forget") don't overlap
any command above.

Hinglish/Punjabi tolerance (further patch): every "open X" command also
accepts Punjabi/Hindi object-first phrasing via the fixed
`_HINGLISH_OPEN_SUFFIX` alternation appended directly after that
command's own target word(s) -- "Chrome kholo", "Chrome khol de",
"Chrome chalao", "Chrome open karo", "Chrome nu open karo" all resolve
to open_chrome exactly like "open Chrome" does, and the same suffix is
reused for every other "open X" command (YouTube, Downloads, VS Code,
Notepad, Calculator, File Explorer, Terminal, Settings). `tell_time`
additionally accepts "Time dass" and "Time ki aa". `system_status` and
`battery_status` needed NO pattern change at all -- both already match
as a substring regardless of trailing words, so "System status dass"
and "Battery kinne percent aa" already worked before this patch (see
the comments on those two Command entries). As with the English
tolerance patch above, this is a small, fixed set of known
transliterations, never fuzzy/typo matching, and the target word itself
is always required exactly -- ordinary Punjabi speech that merely
happens to mention "Chrome" elsewhere in a sentence, with no recognized
verb immediately adjacent, still matches nothing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from app.core.logging_setup import get_logger
from app.security.permissions import PermissionLevel

logger = get_logger("ai.commands")

# --------------------------- normalization ---------------------------

# Deliberately more lenient than app.voice.wakeword's normalizer: it
# keeps '.', '-', ':' and '/' so URL-shaped tokens ("open example.com")
# survive normalization intact, while still stripping other punctuation
# ("Open Chrome!" -> "open chrome") and collapsing case.
#
# Apostrophes are deleted outright (not replaced with a space) so
# contractions collapse into one word exactly like before this patch:
# "what's" -> "whats", not "what s" (which the existing tell_time
# pattern's "whats the time" alternative would no longer match).
_APOSTROPHE_RE = re.compile(r"[’']")

# All OTHER punctuation is replaced with a single space rather than
# deleted, so a Whisper transcript with no space around punctuation
# (e.g. "open,chrome") doesn't get glued into one unmatchable token
# ("openchrome"). This does NOT collapse pre-existing whitespace runs --
# only characters this regex actually matches are touched -- so normal
# multi-space input is left exactly as it was.
# "@" is kept so a spoken/typed email address ("a@b.com") survives for
# email_send; stripping it made that command impossible to match.
_STRIP_RE = re.compile(r"[^a-zA-Z0-9\s\.\-:/@\u0900-\u0963\u0966-\u097F\u0A00-\u0A7F]")

# Common polite/filler phrases that carry no command meaning ("please
# open Chrome", "could you open Chrome", ...). Stripped so the command
# patterns below don't need to separately account for every possible
# politeness wrapper. This is plain, fixed substring removal -- NOT
# fuzzy/typo-tolerant matching of app names or command targets, which
# stays deliberately exact for safety (see COMMAND_REGISTRY below).
_FILLER_RE = re.compile(
    r"\b(?:please|kindly|could you|can you|would you|will you)\b"
)
_STRIP_RE_ANY_CASE = re.compile(_STRIP_RE.pattern, re.IGNORECASE)
_FILLER_RE_ANY_CASE = re.compile(_FILLER_RE.pattern, re.IGNORECASE)

# Fixed, deterministic Hinglish/Punjabi "open" suffix -- appended after a
# literal app/target name to accept phrasings like "Chrome kholo" (object
# first, verb last -- normal Punjabi/Hindi word order) alongside the
# English "open Chrome" (verb first). Optional "nu" is the Punjabi object
# marker ("Chrome nu open karo"). This is a small, fixed alternation of
# known transliterations -- NOT fuzzy/typo-tolerant matching -- and it
# only ever applies immediately after one of the fixed target words
# already required by each command's pattern below, so it can't turn
# unrelated Punjabi speech that merely happens to mention an app name
# into a command (see test_hinglish_phrase_requires_verb_immediately_
# after_target and the "does not widen what can match" tests).
_HINGLISH_OPEN_SUFFIX = r"\s*(?:nu\s+)?(?:kholo|khol\s+de|khol\s+do|khol|chalao|open\s+kar(?:o|\s+do|\s+de)?)\b"
# Optional Punjabi/Hindi "do it" ending after a verb: "search karo",
# "search kar do", "labh de" ...
_KAR_SUFFIX = r"(?:\s+(?:kar\s+do|kar\s+de|kar\s+dyo|karo|kardo|karde|kar|karna|kariye|de|do|dyo))?"
_SEARCH_VERB = r"(?:search|labh|labho|dhund|dhoondh|find)"
_YT_ON = r"youtube\s+(?:te|pe|par|on|vich|ch|utte|uttey)"
# "gaana laa / chalaa" on YouTube -- without this, "youtube te gaana laa"
# fell through to spotify_search_play (it only needs "<X> laa").
_PLAY_VERB = r"(?:laa|la|chalaa|chala|lagaa|laga|play|sunaa|suna)"

# Common STT mishearings normalized in command matching ("versus code" / "v.s. code" -> "vs code").
_STT_APP_MISHEARS_RE = re.compile(r"\b(?:versus|v\.?\s*s\.?|we\s+s|vi\s+es)\s+code\b", re.IGNORECASE)


def normalize(text: str, *, keep_case: bool = False) -> str:
    """Lower-case (unless keep_case) and strip punctuation for matching.

    keep_case=True gives the SAME cleaning but keeps capital letters, for
    commands whose captured text is used verbatim (an email subject)."""
    base = text or ""
    if not keep_case:
        base = base.lower()
    no_apostrophes = _APOSTROPHE_RE.sub("", base)
    strip_re = _STRIP_RE_ANY_CASE if keep_case else _STRIP_RE
    filler_re = _FILLER_RE_ANY_CASE if keep_case else _FILLER_RE
    cleaned = strip_re.sub(" ", no_apostrophes).strip()
    cleaned = filler_re.sub(" ", cleaned).strip()
    cleaned = _STT_APP_MISHEARS_RE.sub("VS Code" if keep_case else "vs code", cleaned)
    return cleaned


# Wake prefix stripping pattern for multilingual speech (never strips "Cyber" from "Cyber Singh")
_WAKE_PREFIX_RE = re.compile(
    r"^(?:(?:hey|hi|oye)\s+)?(?:(?:ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ)|ਸਾਈਬਰ\s*ਜੀ|साइबर(?!\s+सिंह)|cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|siber|syber)(?:\s*ji)?[,\s]+)+",
    re.IGNORECASE,
)

# Common multilingual keyword mappings (Gurmukhi & Devanagari -> standard Romanized forms)
_MULTILINGUAL_SUBS: list[tuple[re.Pattern, str]] = [
    # Verbs: open / kholo / chalao
    (re.compile(r"(?:open\s*करो|open\s*ਕਰੋ|ਓਪਨ\s*ਕਰੋ|ਓਪਨ\s*ਕਰ|ਓਪਨ\s*ਕਰ\s*ਦੋ|ਓਪਨ\s*ਕਰ\s*ਦਿਓ|ओपन\s*करो|ओपन\s*कर\s*दो|ओपन\s*कीजिये)", re.IGNORECASE), "open karo"),
    (re.compile(r"(?:ਖੋਲ੍ਹੋ|ਖੋਲੋ|ਖੋਲ੍ਹ\s*ਦੇ|ਖੋਲ੍ਹ\s*ਦਿਓ|ਖੋਲ੍ਹ|ਖੋਲ|खोलो|खोल\s*दो|खोलिए)", re.IGNORECASE), "kholo"),
    (re.compile(r"(?:ਚਲਾਓ|ਚਲਾ\s*ਦਿਓ|ਚਲਾ\s*ਦੇ|ਚਲਾ|चलाओ|चला\s*दो|चलाइए)", re.IGNORECASE), "chalao"),
    (re.compile(r"(?:ਬੰਦ\s*ਕਰੋ|ਬੰਦ\s*ਕਰ\s*ਦਿਓ|ਬੰਦ\s*ਕਰ|बंद\s*करो|बंद\s*कर\s*दो)", re.IGNORECASE), "close karo"),
    # Entities
    (re.compile(r"(?:ਫੇਸਬੁੱਕ|ਫੇਸਬੁਕ|फेसबुक)", re.IGNORECASE), "facebook"),
    (re.compile(r"(?:ਇੰਸਟਾਗ੍ਰਾਮ|ਇੰਸਟਾ|इंस्टाग्राम|इंस्टा)", re.IGNORECASE), "instagram"),
    (re.compile(r"(?:ਯੂਟਿਊਬ|यूट्यूब)", re.IGNORECASE), "youtube"),
    (re.compile(r"(?:ਵੈੱਬਸਾਈਟ|ਵੈਬਸਾਈਟ|ਵੇਬਸਾਈਟ|वेबसाइट)", re.IGNORECASE), "website"),
    (re.compile(r"(?:ਸਾਈਬਰ\s*ਸਿੰਘ|ਸਾਇਬਰ\s*ਸਿੰਘ|साइबर\s*सिंह)", re.IGNORECASE), "cyber singh"),
    (re.compile(r"(?:ਸਾਈਬਰ|ਸਾਇਬਰ|साइबर)", re.IGNORECASE), "cyber"),
    (re.compile(r"(?:ਰੈਫ਼ਰੈਂਸ|ਰੈਫਰੈਂਸ|ਰੇਫਰੈਂਸ|रेफरेंस)", re.IGNORECASE), "reference"),
    (re.compile(r"(?:ਇਮੇਜ|ਤਸਵੀਰ|फ़ोटो|फोटो|ਇਮੇਜ਼)", re.IGNORECASE), "image"),
    (re.compile(r"(?:ਸੋਸ਼ਲ\s*ਮੀਡੀਆ|सोशल\s*मीडिया)", re.IGNORECASE), "social media"),
    (re.compile(r"(?:ਕ੍ਰੋਮ|क्रोम)", re.IGNORECASE), "chrome"),
    (re.compile(r"(?:ਕੈਲਕੁਲੇਟਰ|कैलकुलेटर)", re.IGNORECASE), "calculator"),
    (re.compile(r"(?:ਨੋਟਪੈਡ|नोटपैਡ|नोटपैड)", re.IGNORECASE), "notepad"),
    (re.compile(r"(?:ਸੈਟਿੰਗਜ਼|ਸੈਟਿੰਗ|सेटिंग्स|सेटिंग)", re.IGNORECASE), "settings"),
    (re.compile(r"(?:ਵਟਸਐਪ|व्हाट्सएप|व्हाट्सऐप)", re.IGNORECASE), "whatsapp"),
    (re.compile(r"(?:ਟਰੇਡਿੰਗਵਿਊ|ਟ੍ਰੇਡਿੰਗਵਿਊ|ट्रेडिंगव्यू)", re.IGNORECASE), "tradingview"),
    (re.compile(r"(?:ਪੋਰਟਫੋਲੀਓ|पोर्टफोलियो)", re.IGNORECASE), "portfolio"),
    (re.compile(r"(?:ਏਜੰਟ|ਏਜੈੰਟ|एजेंट)", re.IGNORECASE), "agent"),
    (re.compile(r"(?:ਪੋਸਟ|पोस्ट)", re.IGNORECASE), "post"),
    (re.compile(r"(?:ਬਣਾਓ|ਬਣਾਉ|ਬਣਾ|बनाओ|बनाइये)", re.IGNORECASE), "banao"),
    # Pronouns
    (re.compile(r"(?:ਮੇਰੇ|ਮੇਰਾ|ਮੇਰੀ|मेरे|मेरा|मेरी)", re.IGNORECASE), "mere"),
    (re.compile(r"(?:ਤੁਹਾਨੂੰ|ਤੁਹਾਨੂੰ\s*ਕੀ|आपको|तुम्हें)", re.IGNORECASE), ""),
]


def normalize_multilingual(text: str, *, keep_case: bool = False) -> str:
    """Normalizes multilingual (Gurmukhi, Devanagari, Hinglish) input by stripping
    wake prefixes and transliterating common actions and entities into standard tokens."""
    cleaned = (text or "").strip()
    # Strip leading wake prefixes
    cleaned = _WAKE_PREFIX_RE.sub("", cleaned).strip()
    # Apply keyword substitutions
    for pat, repl in _MULTILINGUAL_SUBS:
        cleaned = pat.sub(repl, cleaned)
    return normalize(cleaned, keep_case=keep_case)


# --------------------------- context / errors ---------------------------

class CommandError(Exception):
    """A recognized command failed to execute (app missing, bad URL, ...).
    Caught by the orchestrator and turned into a spoken error response —
    never a crash, never silently ignored."""


@dataclass
class CommandContext:
    """
    Everything a command handler is allowed to do, injected as plain
    callables so tests can substitute fakes instead of actually
    launching applications, opening URLs, or touching the filesystem.
    See app/ai/orchestrator.py::default_context() for the real
    implementation (backed by app/windows/launcher.py).
    """
    open_application: Callable[[str], None]
    open_url: Callable[[str], None]
    open_folder: Callable[[str], None]
    downloads_path: Callable[[], str]
    get_system_status: Callable[[], dict]
    now: Callable[[], datetime]
    # --- Phase 6: browser automation (app/browser/tools.py) ---
    browser_open: Callable[[], None]
    browser_close: Callable[[], None]
    # Returns the resolved URL actually navigated to (already validated
    # against the allowlist -- see app/browser/tools.py::resolve_allowed_url).
    browser_navigate: Callable[[str], str]
    # Returns the fixed search-engine URL actually opened.
    browser_search: Callable[[str], str]
    browser_read_page: Callable[[], str]
    browser_scroll: Callable[[str], None]
    browser_get_info: Callable[[], dict]
    # --- Phase 7: file management (app/files/tools.py) ---
    # All five confined to a small allowlist of approved folders -- see
    # app/files/tools.py::resolve_safe_path(). No delete callable exists
    # here; create/move both refuse to overwrite an existing destination.
    file_create_folder: Callable[[str, str], str]
    file_create: Callable[[str, str], str]
    file_list: Callable[[str], list]
    file_read: Callable[[str, str], str]
    file_move: Callable[[str, str, str], str]
    # --- Phase 8: coding assistant (app/automation/tools.py) ---
    # All confined to a single approved root (PROJECTS_ROOT) -- see
    # app/automation/tools.py::resolve_project_path(). No git add/
    # commit/push callable exists here; git_pull refuses on a dirty
    # working tree.
    automation_open_vscode: Callable[[str], str]
    automation_git_status: Callable[[str], str]
    automation_git_pull: Callable[[str], str]
    automation_run_tests: Callable[[str], str]
    automation_run_build: Callable[[str], str]
    # --- Phase 9/10: CYBER SINGH EPISODES workflow (app/core/episodes.py,
    # app/youtube/tools.py, app/social/tools.py) ---
    # All SAFE: local status/validation/draft-preparation only. No
    # upload/publish/delete callable exists here -- see the module
    # docstring above.
    episode_prepare: Callable[[int], str]
    episode_status: Callable[[int], str]
    youtube_check_ready: Callable[[int], str]
    youtube_prepare_upload: Callable[[int], str]
    social_prepare_posts: Callable[[int], str]
    # --- Phase 11: local memory (app/memory/tools.py) ---
    # No clear_all callable here -- see the module docstring above.
    memory_remember: Callable[[str, str], None]
    memory_recall: Callable[[str], "str | None"]
    memory_forget: Callable[[str], bool]
    memory_list: Callable[[], list]
    # --- Phase 15: Episode Studio (app/core/episode_studio.py) ---
    # Local directory-tree creation only -- no upload/publish callable
    # here, nothing external. See the module docstring above.
    episode_workspace_create: Callable[[int], str]
    # --- Phase 16: AI Story Engine (app/story/tools.py) ---
    # LOW_RISK: can never fake success (NullAIStoryProvider never
    # returns SUCCESS) -- see that module's docstring for why this one
    # is safe to wire directly, unlike Phase 9/10's provider actions.
    episode_story_analyze: Callable[[int], str]
    # --- Phase 25: CYBER SINGH COMMAND CENTER (app/command_center/) ---
    # Orchestrates the EXISTING stage tools above via the EXISTING
    # EpisodeState -- no new capability is introduced here. All four
    # non-publish callables are LOW_RISK/SAFE (see that package's module
    # docstrings for why they can never bypass confirmation or fake
    # success). command_center_publish is the ONE callable here wired
    # to a CONFIRM_REQUIRED Command -- it is never called except after
    # a real spoken "yes" (app/security/confirmation.py).
    command_center_run_stage: Callable[[int, str, "int | None"], str]
    command_center_run_pipeline: Callable[[int], str]
    command_center_status: Callable[[int], str]
    command_center_image_to_video: Callable[["int | None", "int | None"], str]
    command_center_publish: Callable[[int], str]
    # --- Phase 22: Thumbnail + Metadata (app/thumbnail/, app/metadata/) ---
    # LOW_RISK: metadata generation is deterministic (no AI provider
    # needed); thumbnail generation reuses Phase 17's exact provider
    # boundary and can never fake success. Neither publishes, exports,
    # or touches DaVinci.
    command_center_generate_metadata_fields: Callable[[int, str], str]
    # --- Phase 23: Publishing Center (app/publishing/) ---
    # command_center_request_platform_publish is wired ONLY to a
    # CONFIRM_REQUIRED Command (real spoken "yes" required first).
    # command_center_approve_platform_publish is SAFE -- it can never
    # publish/approve/change state on its own; it only validates an
    # EXACT-matching pending confirmation before forwarding to the
    # existing, unmodified resolution path. See
    # app/publishing/approval.py's module docstring for the full rule.
    command_center_request_platform_publish: Callable[[int, str], str]
    command_center_approve_platform_publish: Callable[[int, "str | None"], str]
    # --- Phase 24: Approval + Safety System (app/approval/) ---
    # All three are SAFE. command_center_cancel_platform_publish can
    # never publish/approve on its own -- same exact-match discipline as
    # command_center_approve_platform_publish above, forwarding to
    # resolve_pending_confirmation(confirmed=False) only on a real
    # match. command_center_approval_preview and
    # command_center_set_visibility are read-only/local-only and never
    # touch the confirmation store's pending state at all.
    command_center_cancel_platform_publish: Callable[[int, "str | None"], str]
    command_center_approval_preview: Callable[[int, "str | None"], str]
    command_center_set_visibility: Callable[[int, str], str]
    # --- Real-world JARVIS control layer (app/windows/launcher.py) ---
    # app_launch_verified checks whether the named allowlisted app is
    # already running (never launches a second time if so), otherwise
    # launches it via the EXISTING, unchanged open_application() above
    # and polls briefly for the real OS process to appear -- returns a
    # dict describing what actually happened; never claims a launch
    # succeeded without checking. app_is_running is the same
    # process-presence check exposed read-only. cyber_singh_folder_path
    # mirrors downloads_path() above for this project's own known
    # source-asset root (app/image/references.py::reference_root(),
    # reused unchanged -- not a new/duplicate path).
    app_launch_verified: Callable[[str], dict]
    app_is_running: Callable[[str], bool]
    cyber_singh_folder_path: Callable[[], str]
    # Verified YouTube open (app/windows/launcher.py::launch_youtube_verified()) --
    # opens the real, visible Chrome directly with the YouTube URL and
    # confirms via a real process check, replacing the old fire-and-forget
    # webbrowser.open()-based path for this one command only. open_url
    # above is untouched and still used by every other command (the
    # generic "open <url>" command, "meri website kholo").
    youtube_open_verified: Callable[[], dict]
    # --- Phase 4: JARVIS computer control ---
    app_focus: Optional[Callable[[str], bool]] = None
    app_close: Optional[Callable[[str], bool]] = None
    file_open_approved: Optional[Callable[[str, str], Any]] = None
    project_folder_path: Optional[Callable[[], str]] = None
    # --- Phase 5: Smart Browser ---
    browser_back: Optional[Callable[[], bool]] = None
    browser_forward: Optional[Callable[[], bool]] = None
    browser_new_tab: Optional[Callable[[Optional[str]], int]] = None
    browser_switch_tab: Optional[Callable[[int], bool]] = None
    browser_close_tab: Optional[Callable[[Optional[int]], bool]] = None
    browser_list_tabs: Optional[Callable[[], list[dict]]] = None
    browser_safe_click: Optional[Callable[[str, Optional[str]], bool]] = None
    browser_safe_fill: Optional[Callable[[str, str], bool]] = None
    # --- Phase 6: Universal Knowledge + Web Intelligence ---
    web_research: Optional[Callable[[str, Optional[str]], str]] = None
    # --- Cyber Phase 7: Google Calendar (app/google/calendar.py) ---
    # All SAFE: read-only listing; create is LOW_RISK (confirmed first).
    calendar_list_events: Optional[Callable[[int], str]] = None
    calendar_today: Optional[Callable[[], str]] = None
    calendar_create: Optional[Callable[[str, str, Optional[str], str], str]] = None
    calendar_quick_add: Optional[Callable[[str], str]] = None


@dataclass
class Command:
    name: str
    permission: PermissionLevel
    pattern: "re.Pattern[str]"
    handle: Callable[["re.Match[str]", CommandContext], str]
    description: str = ""
    # True: match against the transcript with its capital letters kept
    # (the pattern must then be re.IGNORECASE). Only for commands that
    # use captured text verbatim, e.g. an email subject.
    keep_case: bool = False

    def match(self, transcript: str) -> Optional["re.Match[str]"]:
        norm = normalize(transcript, keep_case=self.keep_case)
        m = self.pattern.search(norm)
        if m:
            return m
        multi = normalize_multilingual(transcript, keep_case=self.keep_case)
        if multi and multi != norm:
            return self.pattern.search(multi)
        return None


# ------------------------------ handlers ------------------------------

def _handle_open_chrome(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("chrome")
    return "Opening Chrome."


def _handle_open_youtube(match: "re.Match[str]", ctx: CommandContext) -> str:
    result = ctx.youtube_open_verified()
    if not isinstance(result, dict):
        ctx.open_url("https://www.youtube.com/")
        return "Opening YouTube."
    outcome = result.get("outcome")
    if outcome in ("launched_verified", "request_sent"):
        return "Opening YouTube."
    if outcome == "launched_unverified":
        return "Opening YouTube -- could not confirm Chrome started yet."
    return f"Could not open YouTube: {result.get('error', 'unknown error')}"


# Spoken queries arrive as "Cyber Cyber Singh search karo" -- Punjabi/Hindi
# word order puts the verb LAST, and the wake word is often still at the
# front. These helpers turn that into a clean query ("cyber singh").
# "cyber" is only a wake word when it is NOT the brand name "Cyber Singh".
# Also strips bare wake-only strings ("cyber", "hey cyber") -> ""
# so the assistant's own name is never used as a search query.
_LEADING_WAKE_RE = re.compile(
    r"^(?:(?:hey|hi|oye|cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|siber|syber|ji)(?:\s+|$))+",
    re.IGNORECASE,
)
_TRAILING_POLITE_RE = re.compile(r"\s+(?:ji|please|zara|jaldi)$", re.IGNORECASE)


def _clean_spoken_query(text: str) -> str:
    q = (text or "").strip()
    q = _LEADING_WAKE_RE.sub("", q).strip()
    q = _TRAILING_POLITE_RE.sub("", q).strip()
    return q


def _handle_youtube_search(match: "re.Match[str]", ctx: CommandContext) -> str:
    from urllib.parse import quote_plus

    gd = match.groupdict()
    raw = next(
        (gd[k] for k in ("yt_q1", "yt_q2", "yt_q3", "yt_q4", "yt_q5", "yt_q6", "yt_q7") if gd.get(k)),
        "",
    )
    query = _clean_spoken_query(raw)
    if not query or query.lower() in ("youtube", "you tube", "yt"):
        # No real search query (e.g. only the wake word "Cyber" or "Cyber" was
        # captured) -- simply open YouTube homepage rather than searching for it.
        return _handle_open_youtube(match, ctx)
    # Fixed https URL on youtube.com only; the spoken words are URL-encoded
    # as a search term, never executed.
    ctx.open_url("https://www.youtube.com/results?search_query=" + quote_plus(query))
    return f'YouTube te "{query}" labh rahi aan.'


def _handle_open_downloads(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_folder(ctx.downloads_path())
    return "Opening your Downloads folder."


def _handle_open_vscode(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("vscode")
    return "Opening Visual Studio Code."


def _handle_open_notepad(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("notepad")
    return "Opening Notepad."



# --- Phase 2: Eyes (app/vision/*) -----------------------------------
# One webcam frame -> Gemini vision -> a spoken Punjabi answer. Both
# imports are lazy so a machine without opencv-python still loads the
# command registry; the failure comes back as a speakable sentence.

def _handle_eyes_look(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.vision.capture import CaptureError, capture_webcam_jpeg
    from app.vision.gemini_vision import describe_image

    question = ""
    groups = match.groupdict() if match.groupdict() else {}
    for key in ("question", "question2"):
        value = (groups.get(key) or "").strip()
        if value:
            question = value
            break
    if not question:
        question = "Camera vich ki dikh reha? Chhota te sidha jawab de."

    try:
        frame = capture_webcam_jpeg()
    except CaptureError as exc:
        return str(exc)

    return describe_image(frame, question)


# --- Phase 3: Watch (screen vision) -----------------------------------
# One screen screenshot -> Gemini vision -> a spoken Punjabi answer.
# Both imports are lazy so a machine without mss/Pillow still loads
# the command registry; the failure comes back as a speakable sentence.

def _handle_watch_screen(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.vision.capture import CaptureError, capture_screen_jpeg
    from app.vision.gemini_vision import describe_image

    question = ""
    groups = match.groupdict() if match.groupdict() else {}
    for key in ("question", "question2"):
        value = (groups.get(key) or "").strip()
        if value:
            question = value
            break
    if not question:
        question = "Screen te ki dikh reha? Chhota te sidha jawab de."

    try:
        frame = capture_screen_jpeg()
    except CaptureError as exc:
        return str(exc)

    return describe_image(frame, question, mime_type="image/jpeg")


# --- Screen recording ---------------

def _handle_screen_record_start(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.video.screen_recorder import start_recording
    ok, info = start_recording("screen")
    if ok:
        return (
            "ਠੀਕ ਆ ਮਨਜੋਤ ਜੀ, ਸਕਰੀਨ ਰਿਕਾਰਡਿੰਗ ਸ਼ੁਰੂ ਹੋ ਗਈ। "
            "ਰੋਕਣ ਲਈ ਕਹੋ 'ਰਿਕਾਰਡਿੰਗ ਬੰਦ ਕਰ'। ਫਾਈਲ ਇੱਥੇ ਸੇਵ ਹੋਊ: " + info
        )
    if info.startswith("already:"):
        return "ਰਿਕਾਰਡਿੰਗ ਪਹਿਲਾਂ ਹੀ ਚੱਲ ਰਹੀ ਆ। ਰੋਕਣ ਲਈ ਕਹੋ 'ਰਿਕਾਰਡਿੰਗ ਬੰਦ ਕਰ'।"
    if info == "no_ffmpeg":
        return "ਮਾਫ਼ ਕਰਨਾ, ਲੈਪਟਾਪ ਤੇ ffmpeg ਨਹੀਂ ਮਿਲਿਆ, ਇਸ ਲਈ ਰਿਕਾਰਡਿੰਗ ਸ਼ੁਰੂ ਨਹੀਂ ਹੋਈ।"
    return "ਮਾਫ਼ ਕਰਨਾ, ਸਕਰੀਨ ਰਿਕਾਰਡਿੰਗ ਸ਼ੁਰੂ ਨਹੀਂ ਹੋ ਸਕੀ।"


def _handle_screen_record_stop(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.video.screen_recorder import stop_recording
    ok, path, seconds = stop_recording()
    if not ok:
        return "ਹੁਣ ਕੋਈ ਰਿਕਾਰਡਿੰਗ ਨਹੀਂ ਚੱਲ ਰਹੀ।"
    mins, secs = divmod(int(seconds), 60)
    return f"ਰਿਕਾਰਡਿੰਗ ਬੰਦ ਕਰ ਦਿੱਤੀ। {mins} ਮਿੰਟ {secs} ਸਕਿੰਟ ਦੀ ਵੀਡੀਓ ਸੇਵ ਹੋ ਗਈ: {path}"


# --- Phase 4: Telegram Bot (app/telegram/bot.py) ---------------------

def _handle_telegram_start(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.telegram.bot import get_telegram_bot
    bot = get_telegram_bot()
    return bot.start()


def _handle_telegram_stop(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.telegram.bot import get_telegram_bot
    bot = get_telegram_bot()
    return bot.stop()


def _handle_telegram_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.telegram.bot import get_telegram_bot, is_configured
    if not is_configured():
        return "ਟੈਲੀਗ੍ਰਾਮ ਬੋਟ ਟੋਕਨ ਸੈੱਟ ਨਹੀਂ ਹੈ। .env ਵਿੱਚ TELEGRAM_BOT_TOKEN ਪਾ ਦਿਓ।"
    bot = get_telegram_bot()
    if bot.running:
        return "ਟੈਲੀਗ੍ਰਾਮ ਬੋਟ ਚੱਲ ਰਿਹਾ ਹੈ। ਫ਼ੋਨ ਤੋਂ ਮੈਸੇਜ ਭੇਜ ਸਕਦੇ ਹੋ।"
    return "ਟੈਲੀਗ੍ਰਾਮ ਬੋਟ ਹੁਣ ਬੰਦ ਹੈ। ਚਾਲੂ ਕਰਨ ਲਈ “ਟੈਲੀਗ੍ਰਾਮ ਚਾਲੂ ਕਰੋ” ਬੋਲੋ।"


# --- Phase 5: Gmail & Google Drive (app/google/) ---------------------

def _handle_email_inbox(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.google.gmail import list_inbox
    return list_inbox()


def _handle_email_send(match: "re.Match[str]", ctx: CommandContext) -> str:
    groups = match.groupdict() if match.groupdict() else {}
    # "send email to ..." fills the *2 groups of the second alternative.
    to = (groups.get("to") or groups.get("to2") or "").strip()
    subject = (groups.get("subject") or groups.get("subject2") or "").strip()
    body = (groups.get("body") or groups.get("body2") or "").strip()

    if not to:
        return "ਈਮੇਲ ਕਿਸ ਨੂੰ ਭੇਜਣੀ ਹੈ? ਈਮੇਲ ਐਡਰੈੱਸ ਦੱਸੋ।"
    if not subject:
        return "ਈਮੇਲ ਦਾ ਵਿਸ਼ਾ ਕੀ ਰੱਖਣਾ ਹੈ?"
    if not body:
        body = subject  # Use subject as body if none given

    from app.google.gmail import send_email
    return send_email(to, subject, body)


def email_send_needs_readback(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Voice "email bhej X subject Y body Z": never sends here. Parks the same
    spoken-yes draft as email_draft, so the address is read back first."""
    groups = match.groupdict() if match.groupdict() else {}
    to = (groups.get("to") or groups.get("to2") or "").strip().rstrip(".,")
    subject = (groups.get("subject") or groups.get("subject2") or "").strip()
    body = (groups.get("body") or groups.get("body2") or "").strip()
    if not to:
        return "ਈਮੇਲ ਕਿਸ ਨੂੰ ਭੇਜਣੀ ਹੈ? ਈਮੇਲ ਐਡਰੈੱਸ ਦੱਸੋ।"
    if not subject:
        return "ਈਮੇਲ ਦਾ ਵਿਸ਼ਾ ਕੀ ਰੱਖਣਾ ਹੈ?"
    return park_email_draft(to, subject, body or subject, ctx, transcript=f"send to {to}: {subject}")


_SPELL_SYMBOLS = {".": "ਡੌਟ", "_": "ਅੰਡਰਸਕੋਰ", "-": "ਡੈਸ਼", "+": "ਪਲੱਸ"}


def spell_email_for_speech(address: str) -> str:
    """'cyber.singh06@gmail.com' -> 'c y b e r ਡੌਟ s i n g h 0 6 ਐਟ gmail ਡੌਟ com'.
    The part before "@" is spelled letter by letter (where STT mistakes hide)."""
    local, _, domain = (address or "").strip().partition("@")
    spelled = " ".join(_SPELL_SYMBOLS.get(ch, ch) for ch in local)
    if not domain:
        return spelled
    return f"{spelled} ਐਟ " + " ਡੌਟ ".join(part for part in domain.split(".") if part)


def email_readback(to: str, subject: str, body: str) -> str:
    """Short (2 sentence) Gurmukhi confirmation: spelled address + gist."""
    words = " ".join((body or "").split()).split(" ")
    gist = " ".join(words[:12]) + ("…" if len(words) > 12 else "")
    about = f"ਵਿਸ਼ਾ “{subject}”, ਗੱਲ “{gist}”" if subject and not gist.startswith(subject) else f"ਗੱਲ “{gist}”"
    return (
        f"ਈਮੇਲ {to} ਨੂੰ ਜਾਵੇਗੀ, ਯਾਨੀ {spell_email_for_speech(to)}; {about}। "
        "ਭੇਜਾਂ? “ਹਾਂ” ਜਾਂ “ਭੇਜ ਦਿਓ” ਬੋਲੋ, ਰੱਦ ਲਈ “ਨਹੀਂ” ਜਾਂ “ਰੁਕ ਜਾ”।"
    )


def _handle_email_draft(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Gemini drafts, Cyber reads it aloud, and the send is parked behind a
    pending confirmation: only a spoken "yes" sends (resolve_pending_confirmation)."""
    groups = match.groupdict() if match.groupdict() else {}
    to = (groups.get("to") or groups.get("to2") or "").strip().rstrip(".,")
    topic = (groups.get("topic") or groups.get("topic2") or "").strip()
    # A body dictated word-for-word by the user (multi-turn agent drafting) is
    # used verbatim -- no Gemini rewrite.
    given_body = (groups.get("body") or "").strip()
    given_subject = (groups.get("subject") or "").strip()
    if not to or not (topic or given_body):
        return "ਈਮੇਲ ਕਿਸ ਨੂੰ ਭੇਜਣੀ ਹੈ ਅਤੇ ਉਸ ਵਿੱਚ ਕੀ ਲਿਖਣਾ ਹੈ? ਈਮੇਲ ਐਡਰੈੱਸ ਅਤੇ ਗੱਲ ਦੱਸੋ।"

    from app.google.drafting import draft_email
    if given_body:
        subject = given_subject or (topic or given_body.splitlines()[0])[:60]
        body = given_body
    else:
        draft = draft_email(to, topic)
        if draft is None:
            return "ਡਰਾਫਟ ਨਹੀਂ ਬਣ ਸਕਿਆ, Gemini ਜਵਾਬ ਨਹੀਂ ਦੇ ਰਿਹਾ। ਥੋੜ੍ਹੀ ਦੇਰ ਬਾਅਦ ਫਿਰ ਕੋਸ਼ਿਸ਼ ਕਰੋ।"
        subject, body = draft
        subject = given_subject or subject
    return park_email_draft(to, subject, body, ctx, transcript=f"draft to {to}: {topic or subject}")


def park_email_draft(to: str, subject: str, body: str, ctx: CommandContext, transcript: str = "") -> str:
    """Park the send behind a pending confirmation (only a spoken "yes" sends,
    via resolve_pending_confirmation) and return the short readback."""
    from app.google.drafting import send_approved

    def _send(_m: "re.Match[str]", _ctx: CommandContext) -> str:
        return send_approved(to, subject, body)

    send_cmd = Command(
        name="email_send_draft",
        permission=PermissionLevel.CONFIRM_REQUIRED,
        pattern=re.compile(r"(?!)"),  # never matched by speech; only runs on "yes"
        handle=_send,
        description=f"Send email to {to}: {subject}",
    )
    from app.google.drafting import remember_draft
    from app.security.confirmation import PendingConfirmation, audit_log_entry, get_confirmation_store
    pending = PendingConfirmation(command=send_cmd, match=None, context=ctx,
                                  transcript=transcript or f"draft to {to}: {subject}")
    remember_draft(pending.id, to, subject, body)
    previous = get_confirmation_store().set(pending)
    if previous is not None:
        audit_log_entry(previous.command.name, previous.command.permission,
                        confirmed=False, result="superseded", detail=previous.transcript)
    audit_log_entry(send_cmd.name, send_cmd.permission, confirmed=False, result="pending",
                    detail=f"to={to} subject={subject}")
    return email_readback(to, subject, body)


def _handle_email_search(match: "re.Match[str]", ctx: CommandContext) -> str:
    groups = match.groupdict() if match.groupdict() else {}
    query = (groups.get("query") or "").strip()
    if not query:
        return "ਈਮੇਲ ਵਿੱਚ ਕੀ ਲੱਭਣਾ ਹੈ? ਦੱਸੋ।"
    from app.google.gmail import search_emails
    return search_emails(query)


def _handle_capabilities_intro(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.ai.conversation import CAPABILITIES_REPLY
    return CAPABILITIES_REPLY


def _handle_daily_briefing(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.google.briefing import daily_briefing
    return daily_briefing()


def _handle_email_count(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.google.gmail import get_unread_count
    return get_unread_count()


def _handle_drive_list(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.google.drive import list_recent_files
    return list_recent_files()


def _handle_drive_search(match: "re.Match[str]", ctx: CommandContext) -> str:
    groups = match.groupdict() if match.groupdict() else {}
    query = (groups.get("query") or "").strip()
    if not query:
        return "ਡਰਾਈਵ ਵਿੱਚ ਕੀ ਲੱਭਣਾ ਹੈ? ਫ਼ਾਈਲ ਦਾ ਨਾਂ ਦੱਸੋ।"
    from app.google.drive import search_files
    return search_files(query)


def _handle_drive_storage(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.google.drive import get_storage_info
    return get_storage_info()


def _handle_google_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.google.auth import is_configured, has_token
    if not is_configured():
        return (
            "ਗੂਗਲ ਕ੍ਰੈਡੈਂਸ਼ੀਅਲ ਸੈੱਟ ਨਹੀਂ ਹਨ। .env ਵਿੱਚ GOOGLE_CLIENT_ID ਅਤੇ "
            "GOOGLE_CLIENT_SECRET ਪਾ ਦਿਓ।"
        )
    if not has_token():
        return (
            "ਗੂਗਲ ਹਾਲੇ ਅਥੋਰਾਈਜ਼ ਨਹੀਂ ਹੋਇਆ। ਡੈਸ਼ਬੋਰਡ ਤੇ 'Google Authorize' "
            "ਦਬਾਓ ਜਾਂ python -m app.google.auth ਚਲਾਓ।"
        )
    return "ਗੂਗਲ ਕਨੈਕਟ ਹੈ — ਜੀਮੇਲ, ਡਰਾਈਵ ਅਤੇ ਕੈਲੰਡਰ ਤਿੰਨੋਂ ਕੰਮ ਕਰ ਰਹੇ ਹਨ।"


# --- Phase 6: 3D Second Brain (app/brain3d/engine.py) -----------------

def _handle_brain_show(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Open the 3D brain visualization page."""
    from app.core.config import settings
    port = settings.port
    return (
        f"3D Second Brain page ready aa Sir!\n"
        f"Browser vich jaao: http://127.0.0.1:{port}/brain3d\n"
        f"Tuhade saare memories, commands, te conversations da neural network "
        f"3D vich dekh sakde ho."
    )


def _handle_brain_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Return brain node stats."""
    from app.brain3d.engine import get_brain_status_text
    return get_brain_status_text()


# --- Cyber Phase 7: Google Calendar (app/google/calendar.py) -----------

def _handle_calendar_events(match: "re.Match[str]", ctx: CommandContext) -> str:
    """List upcoming calendar events."""
    from app.google.calendar import list_upcoming_events
    return list_upcoming_events()


def _handle_calendar_today(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Get today's calendar agenda."""
    from app.google.calendar import get_today_agenda
    return get_today_agenda()


def _handle_calendar_create(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Quick-add a calendar event using natural language."""
    groups = match.groupdict() if match.groupdict() else {}
    text = (groups.get("text") or groups.get("text2") or "").strip()
    if not text:
        return "ਕਿਹੜਾ ਇਵੈਂਟ ਬਣਾਉਣਾ ਹੈ? ਇਵੈਂਟ ਦੀ ਡਿਟੇਲ ਦੱਸੋ।"
    from app.google.calendar import quick_add_event
    return quick_add_event(text)


# --- Cyber Phase 8: Spotify Control (app/spotify/player.py) -----------

def _handle_spotify_current(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Show current Spotify track."""
    from app.spotify.player import get_current_track
    return get_current_track()


def _handle_spotify_play(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Play/resume Spotify."""
    from app.spotify.player import play
    return play()


def _handle_spotify_pause(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Pause Spotify."""
    from app.spotify.player import pause
    return pause()


# --- Generic media Play/Pause key (any player: YouTube in Chrome, Spotify, VLC) ---
# Whole-utterance match only: "pause song" / "SONG PAUSE KRO" / "gaana roko" /
# "resume song" / "pause". "play tum hi ho" (a song NAME) never matches, and
# "spotify ..." / "band karo" stay with the Spotify / mute commands.
_MEDIA_OBJ = r"(?:the\s+)?(?:song|songs|gaana|gana|gaane|gane|music|video|track|ਗਾਣਾ|ਗਾਣੇ|ਗੀਤ|ਵੀਡੀਓ|ਮਿਊਜ਼ਿਕ)"
_MEDIA_PAUSE = r"(?:pause|paus|roko|rok|ruko|ruk|ਰੋਕੋ|ਰੋਕ|ਪੌਜ਼|ਪੌਜ)"
_MEDIA_PLAY = r"(?:play|resume|chalao|chalaa|chala|start|ਪਲੇ|ਚਲਾਓ|ਚਲਾ)"
_MEDIA_DO = r"(?:\s+(?:kro|karo|kar\s+do|kar\s+de|kar\s+dyo|kardo|karde|kar|do|de|dyo|ਕਰੋ|ਕਰ\s+ਦਿਓ|ਕਰ|ਦਿਓ|ਦੇ))?"
_MEDIA_PLAY_PAUSE_RE = re.compile(
    r"^(?:"
    r"(?:(?P<obj1>" + _MEDIA_OBJ + r")\s+(?:(?:nu|ko|ਨੂੰ)\s+)?)?"
    r"(?:(?P<pause1>" + _MEDIA_PAUSE + r")|(?P<play1>" + _MEDIA_PLAY + r"))" + _MEDIA_DO +
    r"|(?:(?P<pause2>" + _MEDIA_PAUSE + r")|(?P<play2>play|resume))\s+(?P<obj2>" + _MEDIA_OBJ + r")"
    r")$"
)


def _handle_media_play_pause(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Press the Windows Play/Pause media key -- never mutes audio."""
    from app.windows import launcher
    g = match.groupdict()
    pausing = bool(g.get("pause1") or g.get("pause2"))
    obj = (g.get("obj1") or g.get("obj2") or "").replace("the ", "").strip()
    try:
        launcher.send_media_play_pause()
    except Exception as exc:
        logger.warning("Media play/pause key failed: %s", exc)
        return "ਮੀਡੀਆ ਪਲੇ/ਪੌਜ਼ ਨਹੀਂ ਹੋ ਸਕਿਆ।"
    if obj in ("video", "ਵੀਡੀਓ"):
        return "ਵੀਡੀਓ ਰੋਕ ਦਿੱਤੀ।" if pausing else "ਵੀਡੀਓ ਚਲਾ ਦਿੱਤੀ।"
    if not obj:
        return "ਮੀਡੀਆ ਰੋਕ ਦਿੱਤਾ।" if pausing else "ਮੀਡੀਆ ਫਿਰ ਚਲਾ ਦਿੱਤਾ।"
    return "ਗਾਣਾ ਰੋਕ ਦਿੱਤਾ।" if pausing else "ਗਾਣਾ ਚਲਾ ਦਿੱਤਾ।"


def media_play_pause_match(transcript: str) -> "re.Match[str] | None":
    """The match for a whole-utterance play/pause request, else None."""
    return MEDIA_PLAY_PAUSE_COMMAND.match(transcript)


def _handle_spotify_next(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Next track on Spotify."""
    from app.spotify.player import next_track
    return next_track()


def _handle_spotify_previous(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Previous track on Spotify."""
    from app.spotify.player import previous_track
    return previous_track()


def _handle_spotify_search_play(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Search and play a song on Spotify."""
    groups = match.groupdict() if match.groupdict() else {}
    query = (groups.get("query") or groups.get("query2") or "").strip()
    if not query:
        return "ਕਿਹੜਾ ਗਾਣਾ ਸੁਣਾਵਾਂ? ਗਾਣੇ ਦਾ ਨਾਂ ਦੱਸੋ।"
    from app.spotify.player import search_and_play
    return search_and_play(query)


def _handle_spotify_volume(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Set Spotify volume."""
    groups = match.groupdict() if match.groupdict() else {}
    vol_str = (groups.get("vol") or groups.get("vol2") or "50").strip()
    try:
        vol = int(vol_str)
    except ValueError:
        return "Volume number chahidi ae, jivein 50 ya 80."
    from app.spotify.player import set_volume
    return set_volume(vol)


def _handle_spotify_recent(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Show recently played tracks."""
    from app.spotify.player import get_recently_played
    return get_recently_played()


def _handle_spotify_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Check Spotify connection status."""
    from app.spotify.auth import is_configured, has_token
    if not is_configured():
        return (
            "Spotify credentials set nai hoye. .env vich SPOTIFY_CLIENT_ID te "
            "SPOTIFY_CLIENT_SECRET paa deyi."
        )
    if not has_token():
        return (
            "Spotify authorize nai hoya ajehi. Dashboard te 'Spotify Authorize' "
            "click karo ya python -m app.spotify.auth chalao."
        )
    return "Spotify connected aa — gaane chala sakde ho!"


# --- Cyber Phase 9: WhatsApp (app/whatsapp/client.py) -----------------

def _handle_whatsapp_send(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Send a WhatsApp message."""
    groups = match.groupdict() if match.groupdict() else {}
    to = (groups.get("to") or groups.get("to2") or "").strip()
    msg = (groups.get("msg") or groups.get("msg2") or "").strip()
    if not to:
        return "ਵਟਸਐਪ ਮੈਸੇਜ ਕਿਸ ਨੂੰ ਭੇਜਣਾ ਹੈ? ਫ਼ੋਨ ਨੰਬਰ ਦੱਸੋ।"
    if not msg:
        return "ਕੀ ਮੈਸੇਜ ਭੇਜਣਾ ਹੈ? ਮੈਸੇਜ ਦੱਸੋ।"
    from app.whatsapp.client import send_message
    return send_message(to, msg)


def _handle_whatsapp_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Check WhatsApp connection status."""
    from app.whatsapp.client import get_status
    return get_status()


# --- Cyber Phase 10: System Automation (app/scheduler/scheduler.py) ----

def _handle_scheduler_list(match: "re.Match[str]", ctx: CommandContext) -> str:
    """List all scheduled tasks."""
    from app.scheduler.scheduler import list_tasks
    return list_tasks()


def _handle_scheduler_create(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Create a scheduled task from voice command."""
    groups = match.groupdict() if match.groupdict() else {}
    detail = (groups.get("detail") or groups.get("detail2") or "").strip()
    if not detail:
        return (
            "Ki schedule karna? Dasso, jivein:\n"
            "  'schedule task reminder at 9am check email'\n"
            "  'schedule every 30 minutes system status'"
        )
    # Parse the detail — try to detect type
    from app.scheduler.scheduler import create_task
    detail_lower = detail.lower()

    if "every" in detail_lower or "har" in detail_lower:
        # Interval task — try to parse minutes
        import re as _re
        interval_match = _re.search(r"(?:every|har)\s+(\d+)\s*(?:min|minute|mint)", detail_lower)
        if interval_match:
            minutes = int(interval_match.group(1))
            action_data = _re.sub(r"(?:every|har)\s+\d+\s*(?:min|minute|mint)\w*\s*", "", detail).strip()
            return create_task(
                name=action_data[:30] or f"every-{minutes}min",
                task_type="interval",
                action="notification",
                action_data=action_data or f"Reminder: {minutes} min ho gaye",
                interval_seconds=minutes * 60,
            )

    if "at" in detail_lower or "te" in detail_lower:
        # Daily task — try to parse time
        import re as _re
        time_match = _re.search(r"(?:at|te)\s+(\d{1,2})[:\s]*(\d{2})?\s*(am|pm)?", detail_lower)
        if time_match:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2) or "0")
            ampm = time_match.group(3)
            if ampm == "pm" and hour < 12:
                hour += 12
            if ampm == "am" and hour == 12:
                hour = 0
            daily_time = f"{hour:02d}:{minute:02d}"
            action_data = _re.sub(r"(?:at|te)\s+\d{1,2}[:\s]*\d{0,2}\s*(?:am|pm)?", "", detail).strip()
            return create_task(
                name=action_data[:30] or f"daily-{daily_time}",
                task_type="daily",
                action="notification",
                action_data=action_data or f"Daily reminder at {daily_time}",
                daily_time=daily_time,
            )

    # Default: one-time notification task, run in 1 hour
    from datetime import datetime as _dt, timedelta as _td
    run_at = (_dt.now() + _td(hours=1)).isoformat()
    return create_task(
        name=detail[:30],
        task_type="once",
        action="notification",
        action_data=detail,
        run_at=run_at,
    )


def _handle_scheduler_cancel(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Cancel a scheduled task."""
    groups = match.groupdict() if match.groupdict() else {}
    task_id = (groups.get("id") or groups.get("id2") or "").strip()
    if not task_id:
        return "ਕਿਹੜਾ ਟਾਸਕ ਕੈਂਸਲ ਕਰਨਾ ਹੈ? ਟਾਸਕ ID ਦੱਸੋ।"
    from app.scheduler.scheduler import cancel_task
    return cancel_task(task_id)


def _handle_scheduler_start(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Start the scheduler daemon."""
    from app.scheduler.scheduler import start_scheduler
    return start_scheduler()


def _handle_scheduler_stop(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Stop the scheduler daemon."""
    from app.scheduler.scheduler import stop_scheduler
    return stop_scheduler()


# --- Phase 1: Focus Lock (app/focus/monitor.py) ---------------------
# No AI provider and no network involved: Cyber reads only the Windows
# foreground-window title. Imported lazily inside each handler so the
# command registry stays importable on machines/CI without pywin32.

def _handle_focus_start(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.focus.monitor import focus_monitor

    minutes = 30
    raw_minutes = match.groupdict().get("minutes") if match.groupdict() else None
    if raw_minutes:
        try:
            minutes = max(1, min(int(raw_minutes), 240))
        except (TypeError, ValueError):
            minutes = 30
    return focus_monitor.start(minutes=minutes)


def _handle_focus_stop(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.focus.monitor import focus_monitor

    return focus_monitor.stop()


def _handle_focus_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.focus.monitor import focus_monitor

    return focus_monitor.status()


def _handle_open_calculator(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("calculator")
    return "Opening Calculator."


def _handle_open_file_explorer(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("file_explorer")
    return "Opening File Explorer."


def _handle_open_terminal(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("terminal")
    return "Opening Windows Terminal."


def _handle_open_settings(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_application("settings")
    return "Opening Settings."


# Universal Website & Social Media Destinations
WEBSITE_URL_MAP: dict[str, dict[str, str]] = {
    "facebook": {
        "url": "https://www.facebook.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਫੇਸਬੁੱਕ ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ।",
    },
    "instagram": {
        "url": "https://www.instagram.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਇੰਸਟਾਗ੍ਰਾਮ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "youtube": {
        "url": "https://www.youtube.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਯੂਟਿਊਬ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "personal_website": {
        "url": "https://cybersingh.in",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਤੁਹਾਡੀ ਵੈੱਬਸਾਈਟ ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ।",
    },
    "gmail": {
        "url": "https://mail.google.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਜੀਮੇਲ ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ।",
    },
    "google": {
        "url": "https://www.google.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "whatsapp": {
        "url": "https://web.whatsapp.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਵਟਸਐਪ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "github": {
        "url": "https://github.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਗਿੱਟਹੱਬ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "tradingview": {
        "url": "https://www.tradingview.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਟ੍ਰੇਡਿੰਗਵਿਊ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "twitter": {
        "url": "https://x.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਟਵਿੱਟਰ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "x": {
        "url": "https://x.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਐਕਸ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "linkedin": {
        "url": "https://www.linkedin.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਲਿੰਕਡਇਨ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "behance": {
        "url": "https://www.behance.net/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਬੀਹਾਂਸ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "beacons": {
        "url": "https://beacons.ai/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਬੀਕਨਜ਼ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "fiverr": {
        "url": "https://www.fiverr.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਫਾਈਵਰ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "spotify": {
        "url": "https://open.spotify.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਸਪੌਟੀਫਾਈ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
    "chatgpt": {
        "url": "https://chatgpt.com/",
        "spoken": "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਚੈਟਜੀਪੀਟੀ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।",
    },
}

WEBSITE_ALIAS_MAP: dict[str, str] = {
    "facebook": "facebook",
    "fb": "facebook",
    "instagram": "instagram",
    "insta": "instagram",
    "youtube": "youtube",
    "my website": "personal_website",
    "meri website": "personal_website",
    "my portfolio": "personal_website",
    "mera portfolio": "personal_website",
    "portfolio": "personal_website",
    "personal website": "personal_website",
    "cybersingh": "personal_website",
    "cybersingh.in": "personal_website",
    "website cybersingh.in": "personal_website",
    "gmail": "gmail",
    "email": "gmail",
    "e-mail": "gmail",
    "my email": "gmail",
    "meri email": "gmail",
    "google": "google",
    "whatsapp web": "whatsapp",
    "whatsapp": "whatsapp",
    "github": "github",
    "tradingview": "tradingview",
    "trading view": "tradingview",
    "twitter": "twitter",
    "x": "x",
    "linkedin": "linkedin",
    "behance": "behance",
    "beacons": "beacons",
    "fiverr": "fiverr",
    "spotify": "spotify",
    "chatgpt": "chatgpt",
    "chat gpt": "chatgpt",
}

_URL_DANGEROUS_SCHEMES = ("javascript:", "file:", "data:", "vbscript:", "about:", "blob:", "shell:")
_URL_SHELL_METACHARACTERS = set(";&|`$<>\n\r")
_URL_DOMAIN_REGEX = re.compile(
    r"^(?:https?://)?(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}(?::\d+)?(?:/[^\s]*)?$",
    re.IGNORECASE,
)


def open_named_website(site_name: str, ctx: CommandContext) -> tuple[bool, str, str]:
    """
    Open a named website from WEBSITE_URL_MAP.
    Returns (ok, url, spoken_response).
    """
    key = WEBSITE_ALIAS_MAP.get(site_name.strip().lower(), site_name.strip().lower())
    if key not in WEBSITE_URL_MAP:
        return False, "", "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"
    entry = WEBSITE_URL_MAP[key]
    try:
        ctx.open_url(entry["url"])
        return True, entry["url"], entry["spoken"]
    except Exception as exc:
        logger.warning("Error opening named website %s: %s", site_name, exc)
        return False, entry["url"], "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"


def open_generic_website(url: str, ctx: CommandContext) -> tuple[bool, str, str]:
    """
    Validate, normalize, and open a generic domain URL.
    Returns (ok, normalized_url, spoken_response).
    """
    if not url or not url.strip():
        return False, "", "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"
    cleaned = url.strip()
    low = cleaned.lower()
    for scheme in _URL_DANGEROUS_SCHEMES:
        if low.startswith(scheme):
            return False, "", "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"
    if any(c in _URL_SHELL_METACHARACTERS for c in cleaned):
        return False, "", "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"
    if not _URL_DOMAIN_REGEX.match(cleaned):
        return False, "", "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    norm_url = cleaned if (cleaned.startswith("http://") or cleaned.startswith("https://")) else f"https://{cleaned}"

    if "cybersingh" in low:
        entry = WEBSITE_URL_MAP["personal_website"]
        try:
            ctx.open_url(entry["url"])
            return True, entry["url"], entry["spoken"]
        except Exception:
            return False, entry["url"], "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    try:
        ctx.open_url(cleaned)
        return True, norm_url, f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਖੋਲ੍ਹਣ ਦੀ ਕੋਸ਼ਿਸ਼ ਕੀਤੀ ਹੈ: {cleaned}."
    except Exception as exc:
        logger.warning("Error opening generic website %s: %s", cleaned, exc)
        return False, norm_url, "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"


def _handle_open_url(match: "re.Match[str]", ctx: CommandContext) -> str:
    groups = match.groupdict() if match else {}

    # 1. Security rejection / invalid domains
    if groups.get("blocked_scheme") or groups.get("bad_site") or groups.get("bare_invalid"):
        return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    # 2. Named sites
    named = (groups.get("named_site") or groups.get("named_site_hi") or "").strip().lower()
    if named:
        if named.startswith("website "):
            named = named[8:].strip()
        canonical_key = WEBSITE_ALIAS_MAP.get(named)
        if not canonical_key:
            for alias, target in WEBSITE_ALIAS_MAP.items():
                if alias in named:
                    canonical_key = target
                    break
        if canonical_key and canonical_key in WEBSITE_URL_MAP:
            entry = WEBSITE_URL_MAP[canonical_key]
            try:
                ctx.open_url(entry["url"])
                return entry["spoken"]
            except Exception as exc:
                logger.warning("Failed to open %s: %s", entry["url"], exc)
                return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    # 3. Generic URLs or domains
    raw_url = (groups.get("url") or groups.get("url_hi") or groups.get("url_hi2") or "").strip()
    if not raw_url:
        from app.knowledge.accounts import get_website_url
        raw_url = get_website_url()

    low_url = raw_url.lower()
    for scheme in _URL_DANGEROUS_SCHEMES:
        if low_url.startswith(scheme):
            return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"
    if any(c in _URL_SHELL_METACHARACTERS for c in raw_url):
        return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    if "cybersingh" in low_url:
        entry = WEBSITE_URL_MAP["personal_website"]
        try:
            ctx.open_url(entry["url"])
            return entry["spoken"]
        except Exception as exc:
            logger.warning("Failed to open %s: %s", entry["url"], exc)
            return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    if not _URL_DOMAIN_REGEX.match(raw_url):
        return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"

    try:
        ctx.open_url(raw_url)
        return f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਖੋਲ੍ਹਣ ਦੀ ਕੋਸ਼ਿਸ਼ ਕੀਤੀ ਹੈ: {raw_url}."
    except Exception as exc:
        logger.warning("Failed to open URL %s: %s", raw_url, exc)
        return "ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, ਵੈੱਬਸਾਈਟ ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ।"


def _handle_about_cyber_singh(match: "re.Match[str]", ctx: CommandContext) -> str:
    raw = match.string.lower()
    if any(k in raw for k in ("image", "photo", "reference", "ref", "desktop", "folder", "file", "drive", "labho", "kadho", "dikhao", "kholo", "ਲੱਭੋ", "ਕੱਢੋ", "ਦਿਖਾਓ", "ਖੋਲ੍ਹੋ", "ਪਈਆਂ", "ਫਾਈਲ", "ਇਮੇਜ", "ਫੋਟੋ")):
        from app.files.deep_indexer import get_deep_indexer
        ok, path, msg, item = get_deep_indexer().find_and_open_media(match.string, category="image")
        return msg
    return (
        "ਸਾਈਬਰ ਸਿੰਘ ਮਨਜੋਤ ਸਿੰਘ ਦਾ ਓਰੀਜਨਲ AI ਸਾਇੰਸ-ਫਿਕਸ਼ਨ ਸਟੋਰੀ ਯੂਨੀਵਰਸ ਅਤੇ ਡਿਜੀਟਲ ਕ੍ਰਿਏਟਰ ਬ੍ਰਾਂਡ ਹੈ। "
        "ਇਸ ਵਿੱਚ ਫਿਊਚਰਿਸਟਿਕ ਕਹਾਣੀਆਂ, AI ਐਨੀਮੇਸ਼ਨ ਅਤੇ ਤਕਨਾਲੋਜੀ ਸ਼ਾਮਲ ਹਨ। "
        "ਤੁਸੀਂ ਇਸਨੂੰ cybersingh.in ਵੈੱਬਸਾਈਟ ਅਤੇ ਇੰਸਟਾਗ੍ਰਾਮ @cyber_singh.official 'ਤੇ ਦੇਖ ਸਕਦੇ ਹੋ।"
    )


def _handle_user_social_media(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.knowledge.accounts import (
        format_full_master_accounts_summary_punjabi,
        build_full_accounts_markdown,
        format_single_platform_punjabi,
    )
    from app.knowledge.accounts import answer_accounts_query
    raw = match.string
    reply = answer_accounts_query(raw)
    if reply == format_full_master_accounts_summary_punjabi():
        return f"{reply}\n\n{build_full_accounts_markdown()}"
    return reply


def _handle_tell_time(match: "re.Match[str]", ctx: CommandContext) -> str:
    now = ctx.now()
    formatted = now.strftime("%I:%M %p").lstrip("0")
    return f"It's {formatted}."


def _handle_system_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    status = ctx.get_system_status() or {}
    parts = []
    if status.get("cpu_percent") is not None:
        parts.append(f"CPU at {status['cpu_percent']:.0f} percent")
    if status.get("ram_percent") is not None:
        parts.append(f"RAM at {status['ram_percent']:.0f} percent")
    if status.get("disk_percent") is not None:
        parts.append(f"disk at {status['disk_percent']:.0f} percent")
    battery = status.get("battery")
    if battery:
        parts.append(f"battery at {battery.get('percent', 0):.0f} percent")
    body = ", ".join(parts) if parts else "no system data available"
    return f"System status: {body}."


def _handle_battery_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    status = ctx.get_system_status() or {}
    battery = status.get("battery")
    if not battery:
        return "No battery was detected on this system."
    plugged = "and plugged in" if battery.get("plugged_in") else "and not plugged in"
    return f"Battery at {battery.get('percent', 0):.0f} percent, {plugged}."


def _handle_resource_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    status = ctx.get_system_status() or {}
    parts = []
    if status.get("cpu_percent") is not None:
        parts.append(f"CPU at {status['cpu_percent']:.0f} percent")
    if status.get("ram_percent") is not None:
        parts.append(f"RAM at {status['ram_percent']:.0f} percent")
    if status.get("disk_percent") is not None:
        parts.append(f"storage at {status['disk_percent']:.0f} percent used")
    body = ", ".join(parts) if parts else "no resource data available"
    return f"Resource usage: {body}."


def _handle_browser_open(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.browser_open()
    return "Opening the automated browser."


def _handle_browser_close(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.browser_close()
    return "Closing the automated browser."


def _handle_browser_navigate(match: "re.Match[str]", ctx: CommandContext) -> str:
    target = (match.group("target") or match.group("target2") or "").strip()
    url = ctx.browser_navigate(target)
    return f"Going to {url}."


def _handle_browser_search(match: "re.Match[str]", ctx: CommandContext) -> str:
    gd = match.groupdict()
    query = _clean_spoken_query(
        gd.get("pre_query") or gd.get("query") or gd.get("labh_query") or gd.get("find_query") or ""
    )
    q_lower = query.lower()

    # Route media/image/desktop searches to deep indexer instead of knowledge base text
    if any(k in q_lower for k in ("image", "photo", "reference", "ref", "pic", "desktop", "ਫੋਟੋ", "ਇਮੇਜ", "ਤਸਵੀਰ")):
        from app.files.deep_indexer import get_deep_indexer
        ok, path, msg, item = get_deep_indexer().find_and_open_media(query, category="image")
        return msg

    is_cs_query = (
        any(k in q_lower for k in ("script", "armor", "armour", "turban", "scene", "video", "episode", "website", "lore", "summary", "final", "export"))
        or bool(gd.get("labh_query"))
    )
    if is_cs_query:
        from app.knowledge.search import get_universal_search
        return get_universal_search().search_text(query)
    if not query:
        return "Ki search karan? Dass."
    ctx.browser_search(query)
    return f'"{query}" search kar rahi aan.'


def _handle_browser_read_page(match: "re.Match[str]", ctx: CommandContext) -> str:
    text = ctx.browser_read_page()
    return text if text else "The page appears to be empty."


def _handle_browser_scroll_down(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.browser_scroll("down")
    return "Scrolling down."


def _handle_browser_scroll_up(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.browser_scroll("up")
    return "Scrolling up."


def _handle_browser_get_info(match: "re.Match[str]", ctx: CommandContext) -> str:
    info = ctx.browser_get_info() or {}
    title = info.get("title") or "Untitled page"
    url = info.get("url") or "an unknown URL"
    return f'You are on "{title}" at {url}.'


# --------------------- Phase 7: file management handlers ---------------------

# How many entries a spoken "list files" response names individually
# before summarizing the rest as a count -- kept here (not in
# app/files/tools.py, which returns the raw untruncated list) so it only
# affects what gets SPOKEN, matching app/browser/tools.py's
# DEFAULT_READ_PAGE_MAX_CHARS philosophy of capping speech, not data.
_FILE_LIST_SPEAK_LIMIT = 10


def _handle_file_create_folder(match: "re.Match[str]", ctx: CommandContext) -> str:
    name = (match.group("name") or "").strip()
    location = (match.group("location") or "").strip()
    ctx.file_create_folder(location, name)
    return f'Created a folder called "{name}" in {location}.'


def _handle_file_create(match: "re.Match[str]", ctx: CommandContext) -> str:
    name = (match.group("name") or "").strip()
    location = (match.group("location") or "").strip()
    ctx.file_create(location, name)
    return f'Created a file called "{name}" in {location}.'


def _handle_file_list(match: "re.Match[str]", ctx: CommandContext) -> str:
    location = (match.group("location") or "").strip()
    entries = ctx.file_list(location) or []
    if not entries:
        return f"{location.capitalize()} is empty."
    shown = entries[:_FILE_LIST_SPEAK_LIMIT]
    body = ", ".join(shown)
    remaining = len(entries) - len(shown)
    if remaining > 0:
        body += f", and {remaining} more"
    return f"{location.capitalize()} contains: {body}."


def _handle_file_read(match: "re.Match[str]", ctx: CommandContext) -> str:
    name = (match.group("name") or "").strip()
    location = (match.group("location") or "").strip()
    text = ctx.file_read(location, name)
    return text if text else f'"{name}" appears to be empty.'


def _handle_file_move(match: "re.Match[str]", ctx: CommandContext) -> str:
    name = (match.group("name") or "").strip()
    source = (match.group("source") or "").strip()
    dest = (match.group("dest") or "").strip()
    ctx.file_move(name, source, dest)
    return f'Moved "{name}" from {source} to {dest}.'


# --------------------- Phase 8: coding assistant handlers ---------------------

def _handle_automation_open_vscode(match: "re.Match[str]", ctx: CommandContext) -> str:
    project = (match.group("project") or "").strip()
    ctx.automation_open_vscode(project)
    return f'Opening "{project}" in VS Code.'


def _handle_automation_git_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    project = (match.group("project") or "").strip()
    text = ctx.automation_git_status(project)
    return text if text else "No git status output."


def _handle_automation_git_pull(match: "re.Match[str]", ctx: CommandContext) -> str:
    project = (match.group("project") or "").strip()
    text = ctx.automation_git_pull(project)
    return f'Pulled "{project}": {text}' if text else f'Pulled "{project}".'


def _handle_automation_run_tests(match: "re.Match[str]", ctx: CommandContext) -> str:
    project = (match.group("project") or "").strip()
    ctx.automation_run_tests(project)
    return f'Tests passed for "{project}".'


def _handle_automation_run_build(match: "re.Match[str]", ctx: CommandContext) -> str:
    project = (match.group("project") or "").strip()
    ctx.automation_run_build(project)
    return f'Build succeeded for "{project}".'


# --------------------- Phase 9/10: episode workflow handlers ---------------------

def _handle_episode_prepare(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.episode_prepare(episode_number)


def _handle_episode_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    gd = match.groupdict()
    if gd.get("ep_start") and gd.get("ep_end"):
        from app.knowledge.base import get_knowledge_base
        return get_knowledge_base().get_story_summary(int(gd["ep_start"]), int(gd["ep_end"]))
    if gd.get("episode_pb"):
        from app.knowledge.base import get_knowledge_base
        return get_knowledge_base().get_episode_synopsis(int(gd["episode_pb"]))
    ep_str = gd.get("episode") or gd.get("episode_chk")
    episode_number = int(ep_str)
    return ctx.episode_status(episode_number)


def _handle_youtube_check_ready(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.youtube_check_ready(episode_number)


def _handle_youtube_prepare_upload(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.youtube_prepare_upload(episode_number)


def _handle_social_prepare_posts(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.social_prepare_posts(episode_number)


# --------------------- Phase 11: memory handlers ---------------------

def _handle_memory_remember(match: "re.Match[str]", ctx: CommandContext) -> str:
    key = (match.group("key") or "").strip()
    value = (match.group("value") or "").strip()
    ctx.memory_remember(key, value)
    return f"Got it — I'll remember that {key} is {value}."


def _handle_memory_recall(match: "re.Match[str]", ctx: CommandContext) -> str:
    key = (match.group("key") or "").strip()
    if key.lower() in ("me", "myself", "my preferences", "my projects"):
        try:
            from app.memory.manager import get_personal_memory_store
            store = get_personal_memory_store()
            if "preference" in key.lower():
                return store.inspect_memories(category="PREFERENCE")
            if "project" in key.lower():
                return store.inspect_memories(category="TASK_PROJECT")
            return store.inspect_memories()
        except Exception:
            pass
    value = ctx.memory_recall(key)
    if value is None:
        try:
            from app.memory.manager import get_personal_memory_store
            store = get_personal_memory_store()
            rels = store.retrieve_relevant(key, limit=1)
            if rels:
                return f"You told me: {rels[0].content}."
        except Exception:
            pass
        return f"I don't have anything remembered about {key}."
    return f"You told me {key} is {value}."


def _handle_memory_forget(match: "re.Match[str]", ctx: CommandContext) -> str:
    key = (match.group("key") or "").strip()
    forgotten = ctx.memory_forget(key)
    if not forgotten:
        try:
            from app.memory.manager import get_personal_memory_store
            forgotten = get_personal_memory_store().forget_memory(key)
        except Exception:
            pass
    if forgotten:
        return f"I've forgotten about {key}."
    return f"I didn't have anything remembered about {key}."


def _handle_confirm_yes(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.ai.orchestrator import resolve_pending_confirmation

    result = resolve_pending_confirmation(confirmed=True)
    if not result.ok:
        raise CommandError(result.error)
    return result.response


def _handle_confirm_no(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.ai.orchestrator import resolve_pending_confirmation

    result = resolve_pending_confirmation(confirmed=False)
    if not result.ok:
        raise CommandError(result.error)
    return result.response


def _handle_memory_list(match: "re.Match[str]", ctx: CommandContext) -> str:
    memories = ctx.memory_list() or []
    if not memories:
        try:
            from app.memory.manager import get_personal_memory_store
            p_mems = get_personal_memory_store().list_memories(active_only=True)
            if p_mems:
                shown_p = p_mems[:10]
                body_p = ", ".join(m.content for m in shown_p)
                rem_p = len(p_mems) - len(shown_p)
                if rem_p > 0:
                    body_p += f", and {rem_p} more"
                return f"Here's what I remember: {body_p}."
        except Exception:
            pass
        return "I don't have anything remembered yet."
    shown = memories[:10]
    body = ", ".join(f"{m['key']} is {m['value']}" for m in shown)
    remaining = len(memories) - len(shown)
    if remaining > 0:
        body += f", and {remaining} more"
    return f"Here's what I remember: {body}."


# --------------------- Phase 15: Episode Studio handler ---------------------

def _handle_episode_workspace_create(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.episode_workspace_create(episode_number)


# --------------------- Phase 16: AI Story Engine handler ---------------------

def _handle_episode_story_analyze(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.episode_story_analyze(episode_number)


# --------------------- Phase 25: CYBER SINGH COMMAND CENTER handlers ---------------------
# A handler FACTORY (not a single named handler) is used for the
# per-stage commands below because they are genuinely identical except
# for which fixed stage_key they dispatch -- a justified exception to
# this file's usual "one small named _handle_... function per command"
# convention (see the module docstring), not a step toward a generic
# catch-all handler: the set of valid stage_key values is closed and
# fixed (app/command_center/stages.py::STAGE_TABLE), never derived from
# voice input itself -- only WHICH already-declared stage_key a given
# fixed Command uses is chosen here, at registration time, in code.

def _make_stage_handler(stage_key: str):
    def _handler(match: "re.Match[str]", ctx: CommandContext) -> str:
        ep_raw = match.groupdict().get("episode")
        sc_raw = match.groupdict().get("scene")
        text = match.string.lower()

        if stage_key == "davinci" and "status" in text:
            from app.davinci.tools import get_davinci_status_summary

            if ep_raw is not None:
                ep_num: int | None = int(ep_raw)
            else:
                from app.knowledge.session import get_session_context

                session = get_session_context()
                ep_num = session.active_episode if session else None
            return get_davinci_status_summary(ep_num)

        if ep_raw is None:
            if stage_key == "video_qc":
                from app.knowledge.session import get_session_context
                session = get_session_context()
                if session.active_episode is None:
                    return "Which episode and scene's video would you like to QC? Please specify the episode and scene number."
                episode_number = session.active_episode
                if session.active_scene is not None:
                    scene_number = session.active_scene
                else:
                    from app.core.episodes import get_episode
                    ep = get_episode(episode_number)
                    scenes = (ep.story_analysis or {}).get("scenes", []) if ep else []
                    with_vids = [s for s in scenes if s.get("generated_video_path")]
                    if len(with_vids) == 1:
                        scene_number = with_vids[0]["scene_number"]
                    elif len(with_vids) > 1:
                        return f"Multiple videos found for Episode {episode_number}. Which scene's video would you like to QC?"
                    else:
                        scene_number = None
                return ctx.command_center_run_stage(episode_number, stage_key, scene_number)
            if stage_key == "davinci":
                from app.knowledge.session import get_session_context

                session = get_session_context()
                if session.active_episode is None:
                    return "Which episode would you like to edit in DaVinci Resolve? Please specify the episode number."
                episode_number = session.active_episode
                scene_number = int(sc_raw) if sc_raw else session.active_scene
                return ctx.command_center_run_stage(episode_number, stage_key, scene_number)
            return f"Which episode would you like to run {stage_key} for? Please specify the episode number."
        episode_number = int(ep_raw)
        scene_number = int(sc_raw) if sc_raw else None
        if stage_key == "davinci":
            from app.knowledge.session import get_session_context

            session = get_session_context()
            session.set_active_episode(episode_number)
            if scene_number is not None:
                session.set_active_scene(episode_number, scene_number)
        return ctx.command_center_run_stage(episode_number, stage_key, scene_number)
    return _handler


def _handle_command_center_run_pipeline(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.command_center_run_pipeline(episode_number)


def _handle_command_center_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.command_center_status(episode_number)


def _handle_command_center_publish(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    return ctx.command_center_publish(episode_number)


def _handle_episode_stage_metadata(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    fields_text = match.group("fields") or ""
    return ctx.command_center_generate_metadata_fields(episode_number, fields_text)


def _handle_episode_publish_platform_request(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    platform = match.group("platform")
    return ctx.command_center_request_platform_publish(episode_number, platform)


def _handle_episode_approve_platform_publish(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode") or match.group("episode2"))
    platform = match.group("platform")
    return ctx.command_center_approve_platform_publish(episode_number, platform)


def _handle_episode_cancel_platform_publish(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode") or match.group("episode2"))
    platform = match.group("platform") or match.group("platform2")
    return ctx.command_center_cancel_platform_publish(episode_number, platform)


def _handle_episode_approval_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    platform = match.group("platform")
    return ctx.command_center_approval_preview(episode_number, platform)


def _handle_episode_set_visibility(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    visibility = match.group("visibility")
    return ctx.command_center_set_visibility(episode_number, visibility)


def _handle_open_davinci(match: "re.Match[str]", ctx: CommandContext) -> str:
    result = ctx.app_launch_verified("davinci")
    outcome = result.get("outcome")
    if outcome == "already_running":
        return "DaVinci Resolve is already running."
    if outcome == "launched_verified":
        return "DaVinci Resolve ਖੁੱਲ੍ਹ ਗਿਆ।"
    if outcome == "launched_unverified":
        return "Opening DaVinci Resolve -- could not confirm it has started yet."
    return f"Could not open DaVinci Resolve: {result.get('error', 'unknown error')}"


def _handle_open_cyber_singh_folder(match: "re.Match[str]", ctx: CommandContext) -> str:
    ctx.open_folder(ctx.cyber_singh_folder_path())
    return "Opening your Cyber Singh source folder."


# Closed vocabulary -- only the apps app.windows.launcher._PROCESS_NAME_BY_APP
# actually knows how to check are recognized here; anything else simply
# doesn't match this command's pattern at all (see the registry entry).
# Each entry is (APP_ALLOWLIST key, display label) -- a display label
# is stored explicitly rather than derived via .title() so "DaVinci"/
# "VS Code" come out with their real, correct capitalization.
_APP_RUNNING_STATUS_NAMES: dict[str, tuple[str, str]] = {
    "chrome": ("chrome", "Chrome"),
    "google chrome": ("chrome", "Chrome"),
    "davinci": ("davinci", "DaVinci Resolve"),
    "davinci resolve": ("davinci", "DaVinci Resolve"),
    "vscode": ("vscode", "VS Code"),
    "vs code": ("vscode", "VS Code"),
    "versus code": ("vscode", "VS Code"),
    "visual studio code": ("vscode", "VS Code"),
}


def _handle_app_running_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    raw = (match.group("app") or match.group("app2") or "").strip().lower()
    raw = re.sub(r"\s+", " ", raw)
    entry = _APP_RUNNING_STATUS_NAMES.get(raw)
    if entry is None:
        return f"I don't know how to check whether {raw or 'that'} is running."
    key, label = entry
    running = ctx.app_is_running(key)
    return f"{label} is currently running." if running else f"{label} is not currently running."


# ---------------------------------------------------------------------------
# Hardware Controls (JARVIS Stage 1: Volume, Mute, Brightness)
# ---------------------------------------------------------------------------

def _handle_volume_set(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import set_volume
    val_str = match.group("percent") or match.group("percent2") or match.group("percent3")
    if not val_str:
        return "Please specify a volume percentage between 0 and 100."
    target = int(val_str)
    new_vol = set_volume(target)
    if new_vol is None:
        return "Audio volume control is not available."
    return f"Volume set to {new_vol} percent."


def _handle_volume_up(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import change_volume
    new_vol = change_volume(10)
    if new_vol is None:
        return "Audio volume control is not available."
    return f"Volume increased to {new_vol} percent."


def _handle_volume_down(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import change_volume
    new_vol = change_volume(-10)
    if new_vol is None:
        return "Audio volume control is not available."
    return f"Volume decreased to {new_vol} percent."


def _handle_volume_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import get_volume, get_mute
    vol = get_volume()
    if vol is None:
        return "Audio volume control is not available."
    muted = get_mute()
    mute_str = " (currently muted)" if muted else ""
    return f"Current volume is {vol} percent{mute_str}."


def _handle_mute_audio(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import set_mute
    res = set_mute(True)
    if res is None:
        return "Audio mute control is not available."
    return "Audio muted."


def _handle_unmute_audio(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import set_mute, get_volume
    res = set_mute(False)
    if res is None:
        return "Audio unmute control is not available."
    vol = get_volume()
    vol_str = f" at {vol} percent" if vol is not None else ""
    return f"Audio unmuted{vol_str}."


def _handle_brightness_set(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import set_brightness
    val_str = match.group("percent") or match.group("percent2")
    if not val_str:
        return "Please specify a brightness percentage between 0 and 100."
    target = int(val_str)
    new_b = set_brightness(target)
    if new_b is None:
        return "Screen brightness control is not available on this display."
    return f"Screen brightness set to {new_b} percent."


def _handle_brightness_up(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import change_brightness
    new_b = change_brightness(10)
    if new_b is None:
        return "Screen brightness control is not available on this display."
    return f"Screen brightness increased to {new_b} percent."


def _handle_brightness_down(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import change_brightness
    new_b = change_brightness(-10)
    if new_b is None:
        return "Screen brightness control is not available on this display."
    return f"Screen brightness decreased to {new_b} percent."


def _handle_brightness_status(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.system.hardware import get_brightness
    b = get_brightness()
    if b is None:
        return "Screen brightness is not available on this display."
    return f"Current screen brightness is {b} percent."


def _handle_command_center_image_to_video_qualified(match: "re.Match[str]", ctx: CommandContext) -> str:
    episode_number = int(match.group("episode"))
    scene_number = int(match.group("scene"))
    return ctx.command_center_image_to_video(episode_number, scene_number)


def _handle_command_center_image_to_video_ambiguous(match: "re.Match[str]", ctx: CommandContext) -> str:
    text = match.string.lower()
    if "hun" in text or "now" in text:
        from app.knowledge.session import get_session_context
        session = get_session_context()
        if session.has_active_scene():
            return ctx.command_center_image_to_video(session.active_episode, session.active_scene)
    return ctx.command_center_image_to_video(None, None)


# --------------------- Phase 4: JARVIS computer control handlers ---------------------

_ALLOWLISTED_APP_NAMES = r"chrome|google\s+chrome|vscode|vs\s*code|versus\s+code|visual\s+studio\s+code|notepad|calculator|spotify|terminal|settings|davinci(?:\s+resolve)?|explorer"


def _normalize_app_name(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = re.sub(r"\s+", " ", s)
    if "chrome" in s:
        return "chrome"
    if "code" in s:
        return "vscode"
    if "davinci" in s or "resolve" in s:
        return "davinci"
    if "explorer" in s:
        return "explorer"
    return s


def _handle_focus_application(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    app = _normalize_app_name(d.get("app") or d.get("app2") or "")
    if getattr(ctx, "app_focus", None) is not None:
        try:
            ok = ctx.app_focus(app)
            if not ok:
                raise CommandError(f"{app.capitalize()} open nahi hai ya window nahi mili.")
            return f"{app.capitalize()} screen te le aandi hai."
        except Exception as exc:
            raise CommandError(f"{app.capitalize()} focus nahi ho saki: {exc}") from exc

    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.FOCUS_APP,
        target=app,
        permission_level=PermissionLevel.LOW_RISK,
        description=f"Focus application {app}",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_close_application(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    app = _normalize_app_name(d.get("app") or d.get("app2") or "")
    if getattr(ctx, "app_close", None) is not None:
        try:
            ok = ctx.app_close(app)
            if not ok:
                return f"{app.capitalize()} ਪਹਿਲਾਂ ਹੀ ਬੰਦ ਹੈ।"
            return f"{app.capitalize()} ਬੰਦ ਕਰ ਦਿੱਤਾ।"
        except Exception as exc:
            raise CommandError(f"{app.capitalize()} close nahi ho sakya: {exc}") from exc

    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.CLOSE_APP,
        target=app,
        permission_level=PermissionLevel.CONFIRM_REQUIRED,
        description=f"Close application {app}",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_open_spotify(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.OPEN_APP,
        target="spotify",
        permission_level=PermissionLevel.SAFE,
        description="Open Spotify",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_open_chatgpt(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.OPEN_URL,
        target="chatgpt",
        permission_level=PermissionLevel.LOW_RISK,
        description="Open ChatGPT website",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_open_fiverr(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.OPEN_URL,
        target="fiverr",
        permission_level=PermissionLevel.LOW_RISK,
        description="Open Fiverr website",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_open_project_folder(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.OPEN_FOLDER,
        target="project",
        permission_level=PermissionLevel.SAFE,
        description="Open Cyber project root folder",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_open_approved_file(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    filename = (d.get("filename") or d.get("filename2") or "").strip()
    location = (d.get("location") or d.get("location2") or "downloads").strip()
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.OPEN_FILE,
        target=filename,
        parameters={"location": location, "filename": filename},
        permission_level=PermissionLevel.LOW_RISK,
        description=f"Open approved file {filename} in {location}",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


# --------------------- Phase 5: smart browser handlers ---------------------

def _handle_browser_back(match: "re.Match[str]", ctx: CommandContext) -> str:
    if ctx.browser_back is not None:
        success = ctx.browser_back()
        if success:
            return "Going back to the previous page."
        return "Could not go back in browser history."
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="back",
        parameters={"action": "back"},
        permission_level=PermissionLevel.SAFE,
        description="Browser navigate back",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return "Going back to the previous page."


def _handle_browser_forward(match: "re.Match[str]", ctx: CommandContext) -> str:
    if ctx.browser_forward is not None:
        success = ctx.browser_forward()
        if success:
            return "Going forward to the next page."
        return "Could not go forward in browser history."
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="forward",
        parameters={"action": "forward"},
        permission_level=PermissionLevel.SAFE,
        description="Browser navigate forward",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return "Going forward to the next page."


def _handle_browser_new_tab(match: "re.Match[str]", ctx: CommandContext) -> str:
    if ctx.browser_new_tab is not None:
        idx = ctx.browser_new_tab(None)
        return f"Opened a new tab, now on tab {idx + 1}."
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="new_tab",
        parameters={"action": "new_tab"},
        permission_level=PermissionLevel.SAFE,
        description="Browser open new tab",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_browser_switch_tab(match: "re.Match[str]", ctx: CommandContext) -> str:
    num_str = match.group("tab_num") or "1"
    try:
        tab_num = int(num_str)
        idx = max(0, tab_num - 1)
    except ValueError:
        idx = 0
    if ctx.browser_switch_tab is not None:
        success = ctx.browser_switch_tab(idx)
        if success:
            return f"Switched to tab {idx + 1}."
        return f"Could not switch to tab {num_str}."
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="switch_tab",
        parameters={"action": "switch_tab", "tab_index": idx},
        permission_level=PermissionLevel.SAFE,
        description=f"Browser switch to tab {idx + 1}",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return f"Switched to tab {idx + 1}."


def _handle_browser_close_tab(match: "re.Match[str]", ctx: CommandContext) -> str:
    if ctx.browser_close_tab is not None:
        success = ctx.browser_close_tab(None)
        if success:
            return "Closed current tab."
        return "Could not close current tab."
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target="close_tab",
        parameters={"action": "close_tab"},
        permission_level=PermissionLevel.SAFE,
        description="Browser close tab",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return "Closed current tab."


def _handle_browser_list_tabs(match: "re.Match[str]", ctx: CommandContext) -> str:
    if ctx.browser_list_tabs is not None:
        tabs = ctx.browser_list_tabs() or []
    else:
        from app.browser.tools import browser_list_all_tabs
        tabs = browser_list_all_tabs() or []
    if not tabs:
        return "No open browser tabs."
    summaries = []
    for t in tabs:
        idx = t.get("index", 0) + 1
        active = " (active)" if t.get("active") else ""
        title = t.get("title") or "Untitled"
        summaries.append(f"Tab {idx}{active}: {title}")
    return f"Open tabs: {'; '.join(summaries)}."


def _handle_browser_safe_click(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    target = (d.get("target") or d.get("target2") or "").strip()
    if not target:
        raise CommandError("No element specified to click.")
    if ctx.browser_safe_click is not None:
        try:
            success = ctx.browser_safe_click(target, None)
        except ValueError as e:
            raise CommandError(str(e))
        if success:
            return f'Clicked on "{target}".'
        return f'Could not click on "{target}".'
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target=target,
        parameters={"action": "click", "selector": target},
        permission_level=PermissionLevel.LOW_RISK,
        description=f"Browser click {target}",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_browser_safe_fill(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    target = (d.get("target") or "").strip()
    val = (d.get("value") or "").strip()
    if not target or not val:
        raise CommandError("Missing field or text to enter.")
    if ctx.browser_safe_fill is not None:
        try:
            success = ctx.browser_safe_fill(target, val)
        except ValueError as e:
            raise CommandError(str(e))
        if success:
            return f'Entered text into "{target}".'
        return f'Could not enter text into "{target}".'
    from app.windows.actions import ComputerAction, ComputerActionType, get_action_executor
    action = ComputerAction(
        action_type=ComputerActionType.BROWSER_ACTION,
        target=target,
        parameters={"action": "fill", "selector": target, "value": val},
        permission_level=PermissionLevel.LOW_RISK,
        description=f"Browser fill {target}",
    )
    res = get_action_executor().execute(action)
    if not res.ok:
        raise CommandError(res.message)
    return res.message


def _handle_web_research(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    topic = (d.get("topic") or "").strip()
    if not topic:
        raise CommandError("No research topic specified.")
    if ctx.web_research is not None:
        return ctx.web_research(topic, None)
    from app.ai.knowledge import get_research_engine
    return get_research_engine().research_and_reply(topic)


def _handle_open_social_media_agent(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.core.config import settings
    url = f"http://{settings.host}:{settings.port}/social-agent"
    ctx.open_url(url)
    return "ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਏਆਈ ਸੋਸ਼ਲ ਮੀਡੀਆ ਏਜੰਟ ਟੀਮ ਡੈਸ਼ਬੋਰਡ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"


def _handle_generate_social_post(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    topic = (d.get("topic") or d.get("topic2") or "").strip()
    if not topic:
        topic = "AI Native Social Media & Cyber Singh Universe"
    from app.agents.social_team import get_social_agent_team
    get_social_agent_team().run_pipeline(topic, include_state=False, async_disk_write=True)
    return f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, {topic} ਬਾਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਪੋਸਟ ਅਤੇ 30-ਸੈਕਿੰਡ ਰੀਲ ਸਕ੍ਰਿਪਟ ਤਿਆਰ ਕਰਕੇ ਅਪਰੂਵਲ ਲਈ ਰੱਖ ਦਿੱਤੀ ਹੈ।"


_PLAYBOOK_KEYWORD_MAP: list[tuple[tuple[str, ...], str]] = [
    (("viral", "post goes viral"), "post_goes_viral"),
    (("calendar", "thin"), "content_calendar_thin"),
    (("search", "demand", "spike"), "search_demand_spikes"),
    (("competitor", "promo"), "competitor_drops_promo"),
    (("one star", "1 star", "review"), "one_star_review_lands"),
    (("ranking", "drop"), "ranking_drops_page"),
    (("ad creative", "fatigue", "creative"), "ad_creative_fatigues"),
    (("11pm", "midnight", "dm", "lead"), "dm_or_lead_at_11pm"),
]


def _handle_run_social_playbook(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    raw_name = (d.get("pb") or d.get("pb2") or "").strip().lower()
    pb_id = "search_demand_spikes"
    for keywords, target_id in _PLAYBOOK_KEYWORD_MAP:
        if any(k in raw_name for k in keywords):
            pb_id = target_id
            break
    from app.agents.social_team import get_social_agent_team
    res = get_social_agent_team().run_playbook(pb_id, include_state=False, async_disk_write=True)
    pb_title = (res.get("playbook") or {}).get("title", pb_id)
    return f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{pb_title}' ਪਲੇਬੁੱਕ ਚਲਾ ਦਿੱਤੀ ਹੈ ਅਤੇ ਡ੍ਰਾਫਟ ਅਪਰੂਵਲ ਲਈ ਤਿਆਰ ਹੈ।"




def _handle_single_platform_account(match: "re.Match[str]", ctx: CommandContext) -> str:
    raw_text = getattr(match, "string", "") or ""
    from app.knowledge.accounts import (
        format_single_platform_punjabi,
        format_full_master_accounts_summary_punjabi,
        build_full_accounts_markdown,
    )
    res = format_single_platform_punjabi(raw_text)
    if res:
        return res
    from app.knowledge.accounts import answer_accounts_query
    return answer_accounts_query(raw_text)

def _handle_notebook_accounts(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.knowledge.accounts import format_full_master_accounts_summary_punjabi, build_full_accounts_markdown
    summary = format_full_master_accounts_summary_punjabi()
    md = build_full_accounts_markdown()
    return f"{summary}\n\n{md}"


def _handle_notebook_emails(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.knowledge.accounts import format_email_map_punjabi
    return format_email_map_punjabi()


def _handle_domain_renewal(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.knowledge.accounts import format_domain_renewal_punjabi
    return format_domain_renewal_punjabi()


def _handle_notebook_web_projects(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.knowledge.accounts import format_web_projects_punjabi
    return format_web_projects_punjabi()


def _handle_notebook_replit(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.knowledge.accounts import format_replit_projects_punjabi
    return format_replit_projects_punjabi()


def _handle_list_laptop_folders(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.files.laptop_indexer import get_laptop_indexer
    return get_laptop_indexer().list_folders_and_projects_punjabi()


def _handle_open_drive(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Open a local drive root in Explorer, or Google Drive in Chrome."""
    d = match.groupdict()
    if d.get("gdrive"):
        ctx.open_url("https://drive.google.com/")
        return "Google Drive khol rahi aan."
    letter = (d.get("letter") or "").upper()
    from pathlib import Path
    root = f"{letter}:\\"
    if not Path(root).exists():
        return f"{letter} ਡਰਾਈਵ laptop ਤੇ ਨਹੀਂ ਲੱਭੀ।"
    ctx.open_folder(root)
    return f"{letter} ਡਰਾਈਵ ਖੋਲ੍ਹ ਦਿੱਤੀ।"


_KNOWN_FOLDERS = (
    ("downloads", r"downloads?|ਡਾਊਨਲੋਡ(?:ਸ|(?:ਜ਼|ਜ਼?))?|डाउनलोड(?:्स|s)?"),
    ("documents", r"documents?|docs?|ਡਾਕੂਮੈਂਟ(?:ਸ|(?:ਜ਼|ਜ਼?))?|ਡਾਕੁਮੈਂਟ(?:ਸ)?|ਦਸਤਾਵੇਜ਼|डॉक्यूमेंट(?:्स|s)?|दस्तावेज़?"),
    ("desktop", r"desktop|ਡੈਸਕਟਾਪ|डेस्कटॉप"),
    ("pictures", r"pictures?|photos?|images?|ਪਿਕਚਰ(?:(?:ਜ਼|ਜ਼?)|ਸ)?|ਫੋਟੋ(?:ਆਂ|(?:ਜ਼|ਜ਼?)|ਸ)?|ਤਸਵੀਰਾਂ|पिक्चर(?:्स|s)?|फोटो"),
    ("music", r"music|songs?|ਮਿਊ(?:ਜ਼|ਜ਼?)ਿਕ|ਗਾਣੇ|ਸੰਗੀਤ|म्यूज़?िक|गाने"),
    ("videos", r"videos?|ਵੀਡੀਓ(?:(?:ਜ਼|ਜ਼?)|ਸ|ਆਂ)?|वीडियो(?:ज़|s)?"),
)
_KNOWN_FOLDER_RE = "|".join(f"(?P<{k}>{v})" for k, v in _KNOWN_FOLDERS)


def _handle_open_known_folder(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Open a standard user folder (Documents, Downloads, Desktop, ...) in Explorer."""
    from pathlib import Path
    key = next((k for k, _ in _KNOWN_FOLDERS if match.groupdict().get(k)), "")
    names = {"downloads": "Downloads", "documents": "Documents", "desktop": "Desktop",
             "pictures": "Pictures", "music": "Music", "videos": "Videos"}
    name = names.get(key)
    if not name:
        return "ਕਿਹੜਾ folder ਖੋਲ੍ਹਣਾ ਹੈ?"
    home = Path.home()
    for base in (home, home / "OneDrive"):
        folder = base / name
        if folder.is_dir():
            ctx.open_folder(str(folder))
            return f"{name} folder ਖੋਲ੍ਹ ਦਿੱਤਾ।"
    return f"{name} folder laptop ਤੇ ਨਹੀਂ ਲੱਭਿਆ।"


def _handle_open_laptop_item(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    target = (d.get("item") or d.get("item2") or d.get("item3") or d.get("item4") or d.get("item5") or "").strip()
    if not target:
        return "ਕਿਰਪਾ ਕਰਕੇ ਫੋਲਡਰ ਜਾਂ ਫਾਈਲ ਦਾ ਨਾਂ ਦੱਸੋ ਜੀ।"
    from app.files.deep_indexer import get_deep_indexer
    ok, path, msg, item = get_deep_indexer().find_and_open_media(target)
    return msg


def _handle_social_media_upload(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    raw = (d.get("platform") or d.get("platform2") or "").lower()
    platform = "instagram"
    if "youtube" in raw or "yt" in raw:
        platform = "youtube"
    elif "linkedin" in raw:
        platform = "linkedin"
    elif "twitter" in raw or raw == "x" or " x " in raw:
        platform = "x"
    elif "pinterest" in raw:
        platform = "pinterest"
    from app.agents.social_publisher import get_social_publisher
    res = get_social_publisher().upload_post(platform=platform)
    return res.get("message", f"{platform.capitalize()} ਤੇ ਪੋਸਟ ਅਪਲੋਡ ਸ਼ੁਰੂ ਕਰ ਦਿੱਤੀ ਗਈ ਹੈ।")


# "CYBER SINGH ek video D drive chhun ke Facebook te upload karo": needs a
# video word + an upload verb + (Facebook or a drive/folder). Plain
# "instagram te video upload karo" stays with social_media_upload.
_SOCIAL_VIDEO_UPLOAD_RE = re.compile(
    r"^(?=.*(?:\bvideos?\b|\bvid\b|ਵੀਡੀਓ|ਵੀਡਿਓ|वीडियो))"
    r"(?=.*(?:\bupload\b|\bpost\b|\bpao\b|\bpaa\s+do\b|ਅਪਲੋਡ|ਪੋਸਟ|ਪਾ\s*ਦਿਓ|ਪਾਓ))"
    r"(?=.*(?:\bfacebook\b|\bfb\b|ਫੇਸਬੁੱਕ|ਫੇਸਬੁਕ|\b[a-e]\s*(?:drive|folder)\b|ਡਰਾਈਵ))"
    r"(?=.*(?:\bfacebook\b|\bfb\b|\binstagram\b|\binsta\b|\byoutube\b|ਫੇਸਬੁੱਕ|ਫੇਸਬੁਕ|ਇੰਸਟਾਗ੍ਰਾਮ|ਯੂਟਿਊਬ))",
    re.IGNORECASE | re.DOTALL,
)
_VIDEO_UPLOAD_PLATFORMS = (
    ("facebook", ("facebook", "fb", "ਫੇਸਬੁੱਕ", "ਫੇਸਬੁਕ"), "ਫੇਸਬੁੱਕ"),
    ("instagram", ("instagram", "insta", "ਇੰਸਟਾਗ੍ਰਾਮ"), "ਇੰਸਟਾਗ੍ਰਾਮ"),
    ("youtube", ("youtube", "ਯੂਟਿਊਬ"), "ਯੂਟਿਊਬ"),
)
_VIDEO_DRIVE_WORDS_RE = re.compile(
    r"\b[a-e]\s*(?:drive|folder)\b|\b[a-e]:\\?|(?:ਡੀ|ਈ|ਸੀ)\s*(?:ਡਰਾਈਵ|ਫੋਲਡਰ)|\b(?:desktop|downloads?|documents?|videos)\b",
    re.IGNORECASE,
)
_VIDEO_QUERY_NOISE_RE = re.compile(
    r"\b(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ek|ikk|ik|koi|video|videos|vid|di|da|de|wali|wala|ton|chon|chhon|chhun|chun|cho|"
    r"vich|ch|ke|kar|karo|kro|krdo|kardo|do|te|upload|post|pao|paa|facebook|fb|instagram|insta|youtube|"
    r"mere|meri|mera|laptop|please|plz)\b"
    r"|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਵੀਡੀਓ|ਵੀਡਿਓ|ਇੱਕ|ਕੋਈ|ਦੀ|ਦਾ|ਤੋਂ|ਚੋਂ|ਵਿੱਚੋਂ|ਵਿੱਚ|ਤੇ|ਅਪਲੋਡ|ਪੋਸਟ|ਕਰੋ|ਕਰ|ਦਿਓ|ਕੇ|ਫੇਸਬੁੱਕ|ਫੇਸਬੁਕ|ਮੇਰੀ|ਮੇਰੇ",
    re.IGNORECASE,
)


def _handle_social_video_upload(match: "re.Match[str]", ctx: CommandContext) -> str:
    """Find a real video (never an image) and set up the platform upload."""
    import subprocess

    text = match.string or ""
    low = text.lower()
    platform, label = "facebook", "ਫੇਸਬੁੱਕ"
    for key, words, pa in _VIDEO_UPLOAD_PLATFORMS:
        if any(w in low for w in words):
            platform, label = key, pa
            break
    from app.files.deep_indexer import extract_location_hint, get_deep_indexer

    _, loc = extract_location_hint(text)
    query = _VIDEO_QUERY_NOISE_RE.sub(" ", _VIDEO_DRIVE_WORDS_RE.sub(" ", text))
    query = " ".join(query.split())
    where = f"{loc.upper()} ਡਰਾਈਵ" if loc and len(loc) == 1 else "ਲੈਪਟਾਪ"
    item = get_deep_indexer().find_video_file(query, loc)
    if not item:
        about = f"‘{query}’ ਵਾਲੀ " if query else ""
        return f"{where} ਵਿੱਚ {about}ਕੋਈ ਵੀਡੀਓ (mp4, mov, mkv, avi, webm) ਨਹੀਂ ਮਿਲੀ, ਇਸ ਲਈ {label} ਨਹੀਂ ਖੋਲ੍ਹੀ। ਵੀਡੀਓ ਦਾ ਨਾਂ ਜਾਂ ਫ਼ੋਲਡਰ ਦੱਸੋ।"

    path = item["path"]
    try:  # show the video selected in Explorer; nothing is opened or played
        subprocess.Popen(["explorer", f"/select,{path}"])
    except Exception:
        logger.warning("explorer /select failed for %s", path, exc_info=True)
    copied = False
    try:
        from app.automation.whatsapp_sender import copy_file_to_windows_clipboard

        copied = bool(copy_file_to_windows_clipboard(path))
    except Exception:
        logger.debug("clipboard copy failed for %s", path, exc_info=True)
    opened = False
    try:
        from app.automation.chrome_bridge import open_social_platform

        opened = bool(open_social_platform(platform)[0])
    except Exception:
        logger.warning("open_social_platform(%s) failed", platform, exc_info=True)

    reply = f"{where} ਵਿੱਚੋਂ ਵੀਡੀਓ ‘{item['name']}’ ਲੱਭ ਲਈ, ਫ਼ੋਲਡਰ ਵਿੱਚ ਚੁਣੀ ਹੋਈ ਹੈ। "
    if opened:
        reply += f"{label} ਖੋਲ੍ਹ ਦਿੱਤੀ ਹੈ। "
    else:
        reply += f"{label} ਨਹੀਂ ਖੁੱਲ੍ਹ ਸਕੀ, Chrome ਵਿੱਚ ਆਪ ਖੋਲ੍ਹੋ। "
    if platform == "facebook":
        reply += "ਅਪਲੋਡ ਪੂਰਾ ਕਰਨ ਲਈ ‘ਫ਼ੋਟੋ/ਵੀਡੀਓ’ ਦਬਾਓ, ਇਹ ਵੀਡੀਓ ਚੁਣੋ, ਫਿਰ ‘ਪੋਸਟ’ ਦਬਾਓ।"
    else:
        reply += "ਅਪਲੋਡ ਪੂਰਾ ਕਰਨ ਲਈ ‘ਬਣਾਓ/ਅਪਲੋਡ’ ਦਬਾਓ, ਇਹ ਵੀਡੀਓ ਚੁਣੋ, ਫਿਰ ਪੋਸਟ ਕਰੋ।"
    if copied:
        reply += " ਵੀਡੀਓ ਕਲਿੱਪਬੋਰਡ ਤੇ ਵੀ ਕਾਪੀ ਹੈ।"
    return reply


def social_video_upload_match(transcript: str) -> "re.Match[str] | None":
    return SOCIAL_VIDEO_UPLOAD_COMMAND.match(transcript)


def _handle_list_drive_or_folder_files(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    target = (
        d.get("target")
        or d.get("target2")
        or d.get("target3")
        or d.get("target4")
        or "E"
    ).strip()
    from app.files.deep_indexer import get_deep_indexer
    ok, msg, items = get_deep_indexer().list_drive_or_folder_contents(target)
    return msg


def _handle_find_image(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    query = (
        d.get("query")
        or d.get("query2")
        or d.get("query3")
        or d.get("query4")
        or d.get("query5")
        or ""
    ).strip()
    loc = (d.get("location") or "").strip()
    raw_text = getattr(match, "string", "") or ""

    # Preserve explicit reference / hero / villain keywords from speech
    ref_terms = []
    if re.search(r"\b(?:reference|refrence|ref|ਰੈਫ਼ਰੈਂਸ|ਰੈਫਰੈਂਸ|ਰੇਫਰੈਂਸ|रेफरेंस)\b", raw_text, re.IGNORECASE):
        ref_terms.append("reference")
    if re.search(r"\b(?:hero|ਹੀਰੋ)\b", raw_text, re.IGNORECASE):
        ref_terms.append("hero")
    if re.search(r"\b(?:villian|villain|ਵਿਲਨ)\b", raw_text, re.IGNORECASE):
        ref_terms.append("villian")
    if re.search(r"\b(?:singha|singh|saiber|ਸਿੰਘਾ|ਸਿੰਘ|ਸਾਇਬਰ)\b", raw_text, re.IGNORECASE) and not any(t in query.lower() for t in ("cyber", "singh")):
        ref_terms.append("cyber singh")
    if ref_terms and not any(t in query.lower() for t in ref_terms):
        query = f"{query} {' '.join(ref_terms)}".strip()

    query = re.sub(
        r"^(?:mainu\s+|main\s+|mere\s+|meri\s+|cyber(?!\s+singh\b)\s+|saiber\s+|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)\s+|ਸਾਇਬਰ(?!\s+ਸਿੰਘ)\s+|ਮੈਨੂੰ\s+|ਮੈ\s+|ਮੇਰੇ\s+|ਮੇਰੀ\s+|ਕਿਰਪਾ ਕਰਕੇ\s+)+",
        "",
        query,
        flags=re.IGNORECASE,
    ).strip()
    query = re.sub(
        r"\s+(?:wali|di|da|de|ਦੀ|ਦਾ|ਦੇ|ਵਾਲੀ|ਵਾਲਾ|ਵਾਲੇ)$",
        "",
        query,
        flags=re.IGNORECASE,
    ).strip()
    if query in ("ਕੋਈ", "koi", "ਇੱਕ", "ikk", "ਕਿਸੇ"):
        query = ""
    from app.files.deep_indexer import get_deep_indexer
    ok, path, msg, item = get_deep_indexer().find_and_open_media(query, category="image", location=loc)
    return msg


def _handle_whatsapp_send_this_image(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    target = (
        d.get("target")
        or d.get("target2")
        or d.get("target3")
        or d.get("target4")
        or d.get("target5")
        or d.get("target6")
        or ""
    ).strip()
    target = re.sub(r"\s+(?:nu|te|number|ਨੰਬਰ|ਨੂੰ|ਤੇ)$", "", target, flags=re.IGNORECASE).strip()
    if not target:
        return "ਕਿਰਪਾ ਕਰਕੇ ਵਟਸਐਪ ਨੰਬਰ ਜਾਂ ਕਾਂਟੈਕਟ ਦਾ ਨਾਂ ਦੱਸੋ ਜੀ।"
    from app.automation.whatsapp_sender import send_whatsapp_media_or_message
    res = send_whatsapp_media_or_message(target_phone_or_name=target, file_path="this")
    return res.get("message", "WhatsApp ਸੁਨੇਹਾ ਭੇਜਣ ਦੀ ਕੋਸ਼ਿਸ਼ ਕੀਤੀ ਗਈ ਹੈ।")


def _handle_whatsapp_send_named_media(match: "re.Match[str]", ctx: CommandContext) -> str:
    d = match.groupdict()
    target = (d.get("target") or d.get("target2") or "").strip()
    query = (d.get("query") or d.get("query2") or "").strip()
    target = re.sub(r"\s+(?:nu|te|number|ਨੰਬਰ|ਨੂੰ|ਤੇ)$", "", target, flags=re.IGNORECASE).strip()
    if not target or not query:
        return "ਕਿਰਪਾ ਕਰਕੇ ਕਾਂਟੈਕਟ ਦਾ ਨਾਂ ਅਤੇ ਫ਼ਾਈਲ ਦਾ ਨਾਂ ਦੱਸੋ ਜੀ।"
    from app.automation.whatsapp_sender import send_whatsapp_media_or_message
    res = send_whatsapp_media_or_message(target_phone_or_name=target, file_path=query)
    return res.get("message", "WhatsApp ਸੁਨੇਹਾ ਭੇਜਣ ਦੀ ਕੋਸ਼ਿਸ਼ ਕੀਤੀ ਗਈ ਹੈ।")


def _handle_live_web_search_and_summarize(match: "re.Match[str]", ctx: CommandContext) -> str:
    raw_prompt = match.string
    from app.automation.web_search_reader import search_web_and_summarize, extract_search_query
    d = match.groupdict()
    query = (d.get("q1") or d.get("q2") or d.get("q3") or d.get("q4") or "").strip()
    if not query:
        query = extract_search_query(raw_prompt)
    if not query:
        return "ਕਿਰਪਾ ਕਰਕੇ ਦੱਸੋ ਕਿ ਗੂਗਲ ਉੱਤੇ ਕੀ ਸਰਚ ਕਰਨਾ ਹੈ ਜੀ।"

    res = search_web_and_summarize(query, open_browser=True, auto_speak=False)
    summary = res.get("spoken_summary") or res.get("message", "")
    markdown_cards = res.get("markdown_cards", "")
    if markdown_cards:
        return f"{summary}\n\n{markdown_cards}"
    return summary


# ------------------------------ registry ------------------------------
# Order matters: the FIRST matching command wins, so specific commands
# ("open chrome", "open youtube", "open downloads") are listed before
# the generic "open <url>" pattern they'd otherwise also match part of.

def _handle_hud_image(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.dashboard.media import generate_preview

    try:
        return generate_preview(match.group("prompt"))
    except (OSError, ValueError) as exc:
        raise CommandError("The generated image could not be saved.") from exc


def _handle_phone_screenshot(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.dashboard.media import capture_phone_preview

    return capture_phone_preview()


def _handle_hud_controls(match: "re.Match[str]", ctx: CommandContext) -> str:
    from app.dashboard.hud import update

    args = match.groupdict()
    update(
        theme=args["theme"],
        reactor=args["reactor"],
        size=args["size"],
        speed=args["speed"],
        reactor_visible=None if args["reactor_visible"] is None else args["reactor_visible"] == "show",
        orbit=None if args["orbit"] is None else args["orbit"] == "orbit",
        diagnostics=None if args["visibility"] is None else args["visibility"] == "show",
        effect=args["effect"],
        reset=args["reset"] is not None,
    )
    if args["clear"]:
        from app.dashboard.media import clear_media

        clear_media()
    return "ਹੋ ਗਿਆ ਜੀ।"


MEDIA_PLAY_PAUSE_COMMAND = Command(
    name="media_play_pause",
    permission=PermissionLevel.SAFE,
    pattern=_MEDIA_PLAY_PAUSE_RE,
    handle=_handle_media_play_pause,
    description='"pause song" / "SONG PAUSE KRO" / "gaana roko" / "resume song" / "pause" — presses the Windows Play/Pause media key.',
)

SOCIAL_VIDEO_UPLOAD_COMMAND = Command(
    name="social_video_upload",
    permission=PermissionLevel.LOW_RISK,
    pattern=_SOCIAL_VIDEO_UPLOAD_RE,
    handle=_handle_social_video_upload,
    description='"CYBER SINGH ek video D drive chhun ke Facebook te upload karo" — finds a video (never an image), selects it in Explorer and opens the platform with upload steps.',
)

COMMAND_REGISTRY: list[Command] = [
    MEDIA_PLAY_PAUSE_COMMAND,
    SOCIAL_VIDEO_UPLOAD_COMMAND,
    Command(
        name="hud_image",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"^(?:(?:cyber(?!\s+singh\b)|saiber)[,\s]+)?(?:generate|make|create) (?:an? )?(?:image|picture) of (?P<prompt>.+)$", re.IGNORECASE),
        handle=_handle_hud_image,
        description='"Generate an image of <subject>" — creates a preview using the configured image provider.',
        keep_case=True,
    ),
    Command(
        name="phone_screenshot",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"^(?:(?:cyber(?!\s+singh\b)|saiber)[,\s]+)?(?:phone screenshot|(?:take )?(?:a )?screenshot of (?:my )?(?:android|phone))[.!?]?$", re.IGNORECASE),
        handle=_handle_phone_screenshot,
        description='"Take a screenshot of my phone" — saves a local preview from the paired Android device.',
    ),
    Command(
        name="hud_controls",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"^(?:(?:cyber(?!\s+singh\b)|saiber)[,\s]+)?(?:"
            r"(?:set (?:the )?hud to|make (?:(?:the )?hud|it)) (?P<theme>cyan|amber|red)"
            r"|(?:set (?:the )?)?reactor (?P<reactor>sphere|ring|wire)"
            r"|reactor size (?P<size>small|medium|large)"
            r"|reactor spin (?P<speed>slow|normal|fast)"
            r"|(?P<reactor_visible>show|hide) reactor"
            r"|(?P<orbit>orbit|dock) (?:the )?preview"
            r"|(?P<visibility>show|hide) (?:diagnostics|(?:the )?systems list)"
            r"|hud (?P<effect>pulse|scan|flash|shake|glitch)"
            r"|(?P<clear>clear (?:the )?(?:display|preview))"
            r"|(?P<reset>reset (?:the )?hud))[.!?]?\s*$",
            re.IGNORECASE,
        ),
        handle=_handle_hud_controls,
        description='"make HUD red", "reactor ring", "show diagnostics", "HUD pulse", "reset HUD".',
    ),
    # --- Screen recording (before watch_screen / close-app patterns) ---
    Command(
        name="screen_record_stop",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:screen\s+)?record(?:ing)?\s+(?:band|stop|bas|khatam|close|off)\b"
            r"|\bstop\s+(?:the\s+)?(?:screen\s+)?recording\b"
            r"|ਰਿਕਾਰਡ(?:ਿੰਗ)?\s+(?:ਬੰਦ|ਸਟਾਪ|ਰੋਕ|ਖਤਮ|close|stop|band)"
            r"|रिकॉर्ड(?:िंग)?\s+(?:बंद|रोक|स्टॉप|close|stop|band)"
        ),
        handle=_handle_screen_record_stop,
        description='"recording band kar", "stop recording", "ਰਿਕਾਰਡਿੰਗ ਬੰਦ ਕਰ" - stops the screen recording and saves the MP4.',
    ),
    Command(
        name="screen_record_start",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bscreen\s+record(?:ing)?\b(?!\s+(?:band|stop|bas|khatam|close|off)\b)"
            r"|\brecord\s+(?:the\s+|my\s+)?screen\b"
            r"|\bstart\s+(?:screen\s+)?recording\b"
            r"|ਸ(?:ਕ|੍ਕ)ਰੀਨ\s+ਰਿਕਾਰਡ(?!\S*\s+(?:ਬੰਦ|ਸਟਾਪ|ਰੋਕ|close|stop))"
            r"|स्क्रीन\s+रिकॉर्ड(?!\S*\s+(?:बंद|रोक|स्टॉप|close|stop))"
        ),
        handle=_handle_screen_record_start,
        description='"Cyber screen record kar", "ਸਕਰੀਨ ਰਿਕਾਰਡ ਕਰ" - starts recording the desktop to Desktop/Recordings.',
    ),
    Command(
        name="eyes_look",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:camera|webcam)\s+(?:naal\s+)?(?:vekh|dekh|check)\w*\b(?:\s+(?P<question>.+))?"
            r"|\bvekh\s+(?:ke\s+)?dass\b(?:\s+(?P<question2>.+))?"
            r"|\bwhat\s+do\s+you\s+see\b"
            r"|\beyes\s+on\b"
            r"|\bmainu\s+vekh\b"
        ),
        handle=_handle_eyes_look,
        description='"camera vekh", "vekh ke dass", "what do you see" - takes one webcam frame and describes it in Punjabi.',
    ),
    Command(
        name="watch_screen",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bscreen\s+(?:naal\s+)?(?:vekh|dekh|check)\w*\b(?:\s+(?P<question>.+))?"
            r"|\bscreen\s+te\s+ki\s+(?:aa|hai|dikh\w*)\b"
            r"|\bwatch\s+(?:the\s+)?screen\b"
            r"|\bscreen\s+check\s+karo\b"
            r"|\bscreen\s+padhh?\b(?:\s+(?P<question2>.+))?"
            r"|\bwhat(?:s|\s+is)\s+on\s+(?:my\s+)?screen\b"
        ),
        handle=_handle_watch_screen,
        description='"screen vekh", "screen te ki aa", "watch screen", "screen check karo", "what\'s on my screen" - takes a screenshot and describes it in Punjabi.',
    ),
    # --- Cyber Phase 4: Telegram Bot Control ---
    Command(
        name="telegram_start",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\btelegram\s+(?:chalu|shuru|start|on)\s*(?:kar|karo)?\b"
            r"|\btelegram\s+bot\s+(?:start|chalu|on)\b"
            r"|\bstart\s+telegram\s*(?:bot)?\b"
        ),
        handle=_handle_telegram_start,
        description='"telegram chalu kar", "start telegram bot" — starts the Telegram bot.',
    ),
    Command(
        name="telegram_stop",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\btelegram\s+(?:band|stop|off|ruk)\s*(?:kar|karo)?\b"
            r"|\btelegram\s+bot\s+(?:stop|band|off)\b"
            r"|\bstop\s+telegram\s*(?:bot)?\b"
        ),
        handle=_handle_telegram_stop,
        description='"telegram band kar", "stop telegram bot" — stops the Telegram bot.',
    ),
    Command(
        name="telegram_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\btelegram\s+(?:status|ki\s+haal)\b"
            r"|\btelegram\s+bot\s+status\b"
            r"|\btelegram\s+chal\s+reha\b"
        ),
        handle=_handle_telegram_status,
        description='"telegram status", "telegram ki haal" — checks if the Telegram bot is running.',
    ),
    # --- Capability self-introduction ---
    Command(
        name="capabilities_intro",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:tusi|tussi|tu|tuc)\s+(?:mere|menu|mainu)?\s*(?:layi\s+)?ki(?:\s+ki)?\s+kar\s+sak(?:de|di|da)\b"
            r"|\bmere\s+layi\s+ki(?:\s+ki)?\s+kar\b"
            r"|\bwhat\s+(?:can|do)\s+you\s+(?:do|offer)(?:\s+for\s+me)?\b"
            r"|\b(?:introduce|tell\s+me\s+about)\s+yourself\b"
            r"|\bapne\s+baare\s+(?:das|dass|dasso)\b"
            r"|ਤੂੰ\s+ਕੀ\s+ਕਰ\s+ਸਕਦੀ|ਤੁਸੀਂ\s+ਮੇਰੇ\s+ਲਈ\s+ਕੀ",
            re.IGNORECASE,
        ),
        handle=_handle_capabilities_intro,
        description='"tusi mere layi ki ki kar sakde ho", "what can you do for me", "introduce yourself" - spoken Punjabi overview of Cyber abilities.',
    ),
    # --- Daily briefing (unread email + tasks + notes, spoken summary) ---
    Command(
        name="daily_briefing",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:daily|morning|today'?s?|ajj\s+d[ae]|aaj\s+k[ae]|meri|mera)\s+(?:briefing|brief)\b"
            r"|\bbriefing\s+(?:de|do|sunao|suna|kar|karo)\b"
            r"|\b(?:give|tell)\s+me\s+(?:my\s+)?(?:daily\s+)?briefing\b"
            r"|^\s*(?:cyber\s+)?(?:daily\s+)?briefing\s*[.!?]*\s*$"
        ),
        handle=_handle_daily_briefing,
        description='"daily briefing", "ajj da briefing", "morning briefing" — speaks unread emails, tasks and notes summarised by Gemini.',
    ),
    # --- Cyber Phase 5: Gmail & Google Drive ---
    Command(
        name="email_inbox",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            # "schedule task ... email check" is a scheduler_create request
            # that merely MENTIONS email -- let it through to the scheduler.
            r"^(?!\s*schedule\b).*?(?:"
            r"\b(?:email|mail|gmail)\s+(?:padh|check|vekh|dekh)\w*\b"
            r"|\binbox\s+(?:check|padh|vekh)\s*(?:kar|karo)?\b"
            r"|\b(?:check|read)\s+(?:my\s+)?(?:email|inbox|gmail)\b"
            r"|\bnayi\s+email\w*\b"
            r"|\bemail\s+ki\w*\s+aay[ia]\b"
            r")"
        ),
        handle=_handle_email_inbox,
        description='"email padh", "inbox check kar", "check my email", "nayi email" — lists unread emails.',
    ),
    Command(
        name="email_count",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:email|mail|gmail)\s+(?:count|kinni|kitni)\b"
            r"|\bkinn[ie]\s+email\b"
            r"|\bhow\s+many\s+(?:unread\s+)?emails?\b"
        ),
        handle=_handle_email_count,
        description='"email kinni", "how many emails" — counts unread emails.',
    ),
    Command(
        name="email_search",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:email|mail|gmail)\s+(?:search|labh|khoj)\s+(?P<query>.+)$"
            r"|\bsearch\s+(?:email|mail|gmail)\s+(?:for\s+)?(?P<query2>.+)$"
        ),
        handle=_handle_email_search,
        description='"email search invoice", "search email for receipt" — searches emails.',
    ),
    Command(
        name="email_send",
        permission=PermissionLevel.CONFIRM_REQUIRED,  # sends as the user: Cyber asks first
        pattern=re.compile(
            r"\b(?:email|mail)\s+bhej\s+(?P<to>\S+@\S+)\s+(?:subject\s+)?(?P<subject>.+?)(?:\s+body\s+(?P<body>.+))?$"
            r"|\bsend\s+(?:an?\s+)?email\s+(?:to\s+)?(?P<to2>\S+@\S+)\s+(?:subject\s+)?(?P<subject2>.+?)(?:\s+body\s+(?P<body2>.+))?$",
            re.IGNORECASE,
        ),
        keep_case=True,  # subject/body are sent exactly as spoken
        handle=_handle_email_send,
        description='"email bhej user@example.com subject Hello" — sends an email.',
    ),
    Command(
        name="email_draft",
        permission=PermissionLevel.SAFE,  # drafting sends nothing; the send is gated by a spoken "yes"
        pattern=re.compile(
            r"\b(?:email|mail)\s+draft\s+(?:kar\s+|karo\s+)?(?:to\s+|nu\s+)?(?P<to>\S+@\S+)\s+(?:about\s+|bare\s+|baare\s+|regarding\s+)?(?P<topic>.+)$"
            r"|\bdraft\s+(?:an?\s+)?(?:email|mail)\s+(?:to\s+)?(?P<to2>\S+@\S+)\s+(?:about\s+|regarding\s+)?(?P<topic2>.+)$",
            re.IGNORECASE,
        ),
        keep_case=True,
        handle=_handle_email_draft,
        description='"email draft kar user@example.com about meeting" — Gemini drafts, Cyber reads it, sends only after "yes".',
    ),
    Command(
        name="drive_list",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bdrive\s+(?:vich\s+)?(?:ki\s+aa|files?|check|vekh|dekh)\b"
            r"|\b(?:google\s+)?drive\s+(?:list|show)\b"
            r"|\bmy\s+drive\s+files?\b"
            r"|\bdrive\s+(?:di(?:yan)?|de)\s+files?\b"
        ),
        handle=_handle_drive_list,
        description='"drive vich ki aa", "drive files", "my drive files" — lists recent Drive files.',
    ),
    Command(
        name="drive_search",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bdrive\s+(?:search|labh|khoj)\s+(?P<query>.+)$"
            r"|\bsearch\s+(?:google\s+)?drive\s+(?:for\s+)?(?P<query2>.+)$"
            r"|\bdrive\s+vich\s+(?P<query3>.+?)\s+labh\b"
        ),
        handle=_handle_drive_search,
        description='"drive search report", "search drive for invoice" — searches Drive files.',
    ),
    Command(
        name="drive_storage",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bdrive\s+(?:storage|space|jagah|kitni\s+jagah)\b"
            r"|\b(?:google\s+)?drive\s+(?:status|info)\b"
            r"|\bdrive\s+(?:vich\s+)?(?:kitni|kinni)\s+(?:jagah|space)\b"
        ),
        handle=_handle_drive_storage,
        description='"drive storage", "drive kitni jagah" — shows Drive storage usage.',
    ),
    Command(
        name="google_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bgoogle\s+(?:status|connection|connected)\b"
            r"|\bgoogle\s+(?:chal|kaam\s+kar)\s+reha\b"
        ),
        handle=_handle_google_status,
        description='"google status" — checks Google API connection status.',
    ),
    # --- Phase 6: 3D Second Brain ---
    Command(
        name="brain_show",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bbrain\s+(?:dikhaa|dikha|show|open|khol)\b"
            r"|\bshow\s+(?:my\s+)?brain\b"
            r"|\b3d\s+brain\s+(?:dikhaa|dikha|show|open|khol)\b"
            r"|\bsecond\s+brain\s+(?:dikhaa|dikha|show|open)\b"
        ),
        handle=_handle_brain_show,
        description='"brain dikhaa", "show brain", "3d brain open" — opens 3D brain visualization.',
    ),
    Command(
        name="brain_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bbrain\s+status\b"
            r"|\bbrain\s+(?:kitne|kinne)\s+(?:node|nodes)\b"
            r"|\b3d\s+brain\s+status\b"
            r"|\bsecond\s+brain\s+status\b"
        ),
        handle=_handle_brain_status,
        description='"brain status", "brain kitne nodes" — shows 3D brain node counts.',
    ),
    # --- Cyber Step 2: AI Native Social Media Agent Team ---
    Command(
        name="open_social_media_agent",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start|show)\s+(?:up\s+)?(?:the\s+|my\s+)?(?:ai\s+)?social(?:\s+media)?\s+agent(?:\s+team|\s+board|\s+dashboard)?\b"
            r"|\b(?:ai\s+)?social(?:\s+media)?\s+(?:agent|team|board|dashboard)(?:\s+team|\s+board|\s+dashboard)?" + _HINGLISH_OPEN_SUFFIX
            + r"|(?:ਸੋਸ਼ਲ\s*(?:ਮੀਡੀਆ\s*)?ਏਜੰਟ\s*(?:ਖੋਲ੍ਹੋ|ਖੋਲੋ|ਚਲਾਓ))|(?:सोशल\s*(?:मीडिया\s*)?एजेंट\s*(?:खोलो|चलाओ))",
            re.IGNORECASE,
        ),
        handle=_handle_open_social_media_agent,
        description='"open social media agent", "social media agent kholo", "ਸੋਸ਼ਲ ਮੀਡੀਆ ਏਜੰਟ ਖੋਲ੍ਹੋ" — opens the AI Native Social Media Agent Team command board.',
    ),
    Command(
        name="generate_social_post",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:generate|create|draft|make|write)\s+(?:a\s+)?(?:social(?:\s+media)?\s+post|reel\s+script)\s+(?:about|on|for)\s+(?P<topic>.+)$"
            r"|^(?P<topic2>.+?)\s+(?:te|baray|bare|layi|ਤੇ|ਬਾਰੇ)\s+(?:social(?:\s+media)?\s+)?post\s+(?:banao|bana|create\s+karo|generate\s+karo|ਬਣਾਓ)\s*$",
            re.IGNORECASE,
        ),
        handle=_handle_generate_social_post,
        description='"generate social post about <topic>", "<topic> te post banao" — runs the 9-agent social pipeline on <topic> and drafts a 30s Reel script + LinkedIn post.',
    ),
    Command(
        name="run_social_playbook",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:run|start|trigger|execute)\s+(?:the\s+)?(?P<pb>.+?)\s+playbook\b"
            r"|\b(?P<pb2>.+?)\s+playbook\s+(?:chalao|chala|run\s+karo|start\s+karo|kholo)\b",
            re.IGNORECASE,
        ),
        handle=_handle_run_social_playbook,
        description='"run viral post playbook", "content calendar playbook chalao" — executes one of the 8 social media agent event playbooks.',
    ),
    # --- Cyber Notebook Accounts & Knowledge ---
    Command(
        name="notebook_replit",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\breplit\s+(?:accounts?\s+)?(?:dasso|projects?|te\s+ki\s+hai)\b"
            r"|\breplit\s+accounts?\b",
            re.IGNORECASE,
        ),
        handle=_handle_notebook_replit,
        description='"replit accounts dasso" — lists Replit projects (Heaven Beauty Salon, Cyber Singh Portfolio) and account.',
    ),
    Command(
        name="notebook_emails",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bkis\s+account\s+te\s+kehri\s+email\s+lagi\s+hai\b"
            r"|\bemail\s+accounts?\s+dasso\b"
            r"|\bwhich\s+email\s+is\s+on\s+which\s+account\b"
            r"|\b(?:show|list)\s+(?:all\s+)?emails?\s+(?:mapping|list)\b",
            re.IGNORECASE,
        ),
        handle=_handle_notebook_emails,
        description='"kis account te kehri email lagi hai" — speaks the 6 master email accounts and their associated platforms.',
    ),
    Command(
        name="single_platform_account",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?P<platform>instagram|facebook|youtube|github|fiverr|promptbase|replit|canva|beacons"
            r"|ਇੰਸਟਾਗ੍ਰਾਮ|ਇੰਸਟਾ|ਫੇਸਬੁੱਕ|ਯੂਟਿਊਬ|ਗਿੱਟਹੱਬ|ਕੈਨਵਾ|ਬੀਕਨਜ਼)\s+(?:de|da|te|ਤੇ|ਦੇ|ਦਾ|ਵਾਲੇ|ਵਾਲੀਆਂ)?\s*(?:kede|kehde|kine|kehri|ਕਿਹੜੇ|ਕਿਹੜੀ|ਕਿੰਨੇ)?\s*(?:accounts|pages|channels|profiles?|ਲਿੰਕ|ਅਕਾਊਂਟ|ਪੇਜ|ਆਈਡੀ|ਚੈਨਲ|ਖਾਤੇ)\b"
            r"|\b(?:kede|kehde|kehri|kine|ਕਿਹੜੇ|ਕਿਹੜੀ|ਕਿੰਨੇ|ਦੱਸੋ|ਦੱਸ)\s+(?P<platform2>instagram|facebook|youtube|github|fiverr|promptbase|replit|canva|beacons"
            r"|ਇੰਸਟਾਗ੍ਰਾਮ|ਇੰਸਟਾ|ਫੇਸਬੁੱਕ|ਯੂਟਿਊਬ|ਗਿੱਟਹੱਬ)\s+(?:accounts|pages|channels|profiles?|ਲਿੰਕ|ਅਕਾਊਂਟ|ਪੇਜ|ਆਈਡੀ|ਚੈਨਲ|ਖਾਤੇ)\b",
            re.IGNORECASE,
        ),
        handle=_handle_single_platform_account,
        description='"Instagram de kede accounts han", "Facebook te kine pages han" — speaks specific platform handles and links.',
    ),
    Command(
        name="notebook_accounts",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"(?<!replit\s)(?<!email\s)\b(?:mere\s+)?(?:saare\s+)?accounts?\s+(?:dasso|show|list|batao)\b"
            r"|\b(?:show|list)\s+(?:all\s+)?(?:my\s+)?accounts?\b"
            r"|\bnotebook\s+accounts?\b"
            r"|^(?:ਮੇਰੇ\s+)?(?:ਸਾਰੇ\s+)?ਅਕਾਊਂਟਸ(?:\s+ਦੱਸੋ|\s+ਦੀ\s+ਲਿਸਟ(?:\s+ਦੱਸੋ)?)?\s*$"
            r"|^(?:ਮੇਰੀਆਂ\s+)?(?:ਸਾਰੀਆਂ\s+)?ਆਈਡੀਆਂ(?:\s+ਦੱਸੋ|\s+ਬਾਰੇ\s+ਦੱਸੋ)?\s*$",
            re.IGNORECASE,
        ),
        handle=_handle_notebook_accounts,
        description='"mere saare accounts dasso", "ਮੇਰੇ ਸਾਰੇ ਅਕਾਊਂਟਸ ਦੱਸੋ" — speaks Manjot Singh\'s registered notebook accounts and services.',
    ),
    Command(
        name="domain_renewal",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bdomain\s+kadon\s+renew\s+hona\b"
            r"|\bdomain\s+renewal(?:\s+date)?\b"
            r"|\bcybersingh(?:\.in)?\s+renewal\b"
            r"|\bdomain\s+expiry\b",
            re.IGNORECASE,
        ),
        handle=_handle_domain_renewal,
        description='"domain kadon renew hona" — speaks cybersingh.in renewal date (27 October 2027) and registrar details.',
    ),
    Command(
        name="notebook_web_projects",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:mere\s+)?(?:practical\s+)?web\s+projects?\s+(?:dasso|list|show)\b"
            r"|\b(?:list|show)\s+(?:practical\s+)?web\s+projects?\b"
            r"|\bnotion\s+web\s+projects?\b",
            re.IGNORECASE,
        ),
        handle=_handle_notebook_web_projects,
        description='"mere web projects dasso" — lists the 8 practical web projects and Notion portfolio.',
    ),
    # --- Cyber Laptop File & Folder Indexer ---
    Command(
        name="list_laptop_folders",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bmere\s+laptop\s+ch\s+kehre\s+folders?\s+te\s+projects?\s+ne\b"
            r"|\blaptop\s+folders?\s+dasso\b"
            r"|\blaptop\s+files?\s+dasso\b"
            r"|\blist\s+(?:laptop\s+)?(?:folders|projects)\b",
            re.IGNORECASE,
        ),
        handle=_handle_list_laptop_folders,
        description='"mere laptop ch kehre folders te projects ne" — indexes and lists top user folders and active projects.',
    ),
    Command(
        name="open_known_folder",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"^(?!.*\bdownloads?\b)(?!.*\b(?:file|files|project|in|cyber|fiverr)\b)(?=.*(?:\b(?:open|kholo|khol|launch|chalao|show|dikhao|dikha)\b|ਖੋਲ੍ਹ|ਖੋਲ|ਦਿਖਾ|खोल|दिखा))"
            r"(?:.*?\b)?(?:" + _KNOWN_FOLDER_RE + r")(?:\s*(?:folder|ਫੋਲਡਰ|फोल्डर))?\b(?!\.\w)",
            re.IGNORECASE,
        ),
        handle=_handle_open_known_folder,
        description='"Documents kholo", "ਡਾਊਨਲੋਡ ਖੋਲ੍ਹੋ", "open Desktop", "Pictures folder kholo" — opens a standard user folder in Explorer.',
    ),
    Command(
        name="open_laptop_item",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            # Leave phrases that dedicated commands own (File Explorer, the
            # Cyber Singh / project folders, "open file X in <folder>").
            r"^(?!.*\b(?:file\s+explorer|cyber\s+singh|project\s+folder)\b)"
            r"(?!.*\bopen\s+file\s+\S+\s+in\s+\w+)"
            r"(?!.*\bopen\s+project\s+\S+\s+in\s+(?:vs\s*code|visual\s+studio\s+code|vscode)\b)"  # automation_open_vscode owns this
            r"(?!\s*downloads?\s+folder\s+(?:kholo|open)\s*$)"  # open_downloads owns this
            r"(?:.*?\b(?:open|kholo|show)\s+(?:folder|file|project)\s+(?P<item>[a-zA-Z0-9_\-\.\s]+)"
            r"|^(?P<item2>[a-zA-Z0-9_\-\.\s]+?)\s+(?:folder|file|project)\s+(?:kholo|open)$"
            r"|.*?\bfind\s+file\s+(?P<item3>[a-zA-Z0-9_\-\.\s]+)"
            r"|^(?P<item4>[a-zA-Z0-9_\-\.\s]+?)\s+file\s+labho\b"
            r"|^(?P<item5>.+?)\s+(?:ਫੋਲਡਰ\s+ਖੋਲ੍ਹੋ|ਫਾਈਲ\s+ਲੱਭੋ|ਫਾਈਲ\s+ਖੋਲ੍ਹੋ|ਫੋਲਡਰ\s+ਦਿਖਾਓ)\s*$)",
            re.IGNORECASE,
        ),
        handle=_handle_open_laptop_item,
        description='"open folder Desktop", "test folder kholo", "find file notes.txt", "<name> ਫੋਲਡਰ ਖੋਲ੍ਹੋ" — finds and opens item on user laptop.',
    ),
    Command(
        name="list_drive_or_folder_files",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"(?:(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ))\s*[,:]?\s*)?(?:mere\s+|ਮੇਰੇ\s+)?(?:\b(?:pc|laptop|computer)\s+(?:de|vich|te|ਦੇ|ਵਿੱਚ|ਚ|ਤੇ)\s+)?(?P<target>[a-zA-Z0-9_\-\s]+?)\s+(?:folder|drive|ਡਰਾਈਵ|ਫੋਲਡਰ|ਡਰਾਈਵਾਂ|ਫੋਲਡਰਾਂ)(?:\s+(?:vich|ch|te|ਤੋਂ|ਵਿੱਚ|ਚ|ਤੇ))?\s+(?:kehdiyan|kehri|kihdiya|kehdia|ਕਿਹੜੀਆਂ|ਕਿਹੜੇ|ਕਿਹੜਾ)[\s\-]+(?:kehdiyan|kehri|ਕਿਹੜੀਆਂ)?\s*(?:files|folders|ਫਾਈਲਾਂ|ਫਾਈਲ|ਫੋਲਡਰ)\s*(?:paiyan|paiya|ne|aa|ਹਨ|ਨੇ|ਪਈਆਂ|ਪਈਆਂ ਵਾ)?\s*(?:\?)*"
            r"|^(?:(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ))\s*[,:]?\s*)?(?:mere\s+|ਮੇਰੇ\s+)?(?:pc|laptop)?\s*(?:de\s+|ਦੇ\s+)?(?P<target2>[a-zA-Z0-9_\-\s]+?)\s+(?:folder|drive|ਡਰਾਈਵ|ਫੋਲਡਰ)\s+(?:vich|ch|te|ਵਿੱਚ|ਚ|ਤੇ)?\s*(?:ki\s+hai|ki\s+kujh\s+hai|ਕੀ\s+ਹੈ|ਕੀ\s+ਕੁਝ\s+ਹੈ|ਕੀ\s+ਪਿਆ|ਕੀ\s+ਪਿਆ\s+ਹੈ)\s*(?:\?)*$"
            r"|\b(?:list|show|dasso|tell\s+me)\s+(?:files|folders|contents)\s+(?:in|of)\s+(?!(?:my\s+|the\s+)?(?:documents|downloads)\s*$)(?P<target3>[a-zA-Z0-9_\\\-:\s]+?)(?:\s+drive|\s+folder)?$"
            r"|^(?P<target4>desktop|downloads|documents|pictures|e|d|c)\s+(?:te|ch|vich|ਵਿੱਚ|ਤੇ)\s+(?:kehdiyan|ਕਿਹੜੀਆਂ)\s+(?:files|ਫਾਈਲਾਂ)\s*(?:ne|paiyan|aa|ਹਨ|ਪਈਆਂ|ਪਈਆਂ ਵਾ)?\s*$",
            re.IGNORECASE,
        ),
        handle=_handle_list_drive_or_folder_files,
        description='"E folder ch kehdiyan files paiyan ne", "ਮੇਰੇ PC ਦੇ E ਫੋਲਡਰ ਵਿੱਚ ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ ਪਈਆਂ ਵਾ" — lists files and folders inside specified drive or folder in Gurmukhi.',
    ),
    # --- Cyber Social Media 1-Click & Voice Uploader ---
    Command(
        name="social_media_upload",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?P<platform>instagram|youtube|linkedin|twitter|x|pinterest)\s+te\s+(?:post|video|pin)\s+(?:upload\s+karo|pao)\b"
            r"|\bupload\s+(?:post|video|pin)\s+to\s+(?P<platform2>instagram|youtube|linkedin|twitter|x|pinterest)\b",
            re.IGNORECASE,
        ),
        handle=_handle_social_media_upload,
        description='"instagram te post upload karo" — prepares caption on clipboard, opens media folder and platform uploader.',
    ),
    # --- Cyber Image Finder & WhatsApp Automation ---
    Command(
        name="find_image",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            # Episode-pipeline phrases ("verify episode 11 scene 1 image",
            # "make a video from this image") belong to the episode commands.
            r"^(?!.*\bepisode\b)(?!.*\bvideo\s+(?:from|out\s+of)\s+(?:this|the|that)\s+image\b)(?:"
            r"\b(?:find|search|show|get|open|labho|kadho|dikhao)\s+(?:reference\s+image|ref\s+image|image|photo|tasveer|pic|picture)\s+(?P<query>.+)$"
            r"|^(?:(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ))\s*[,:]?\s*)?(?:mainu\s+|ਮੈਨੂੰ\s+)?(?P<query2>.+?)\s*(?:di\s+|da\s+|de\s+|ਦੀ\s+|ਦਾ\s+|ਦੇ\s+|wali\s+|ਵਾਲੀ\s+|ਵਾਲਾ\s+|ਵਾਲੇ\s+)?(?:reference\s+image|ref\s+image|image|photo|tasveer|pic|picture|ਇਮੇਜ|ਫੋਟੋ|ਤਸਵੀਰ|रेफरेंस\s+इमेज|इमेज|फोटो)(?:\s+(?P<location>desktop|downloads|documents|pictures|ਡੈਸਕਟਾਪ|ਡਾਊਨਲੋਡ))?(?:\s+(?:vich|ch|te|ton|ਤੋਂ|ਤੇ|ਵਿੱਚ|ਚ))?\s*(?:dikhao|kadho|labho|kholo|find\s+karo|ਕੱਢੋ|ਲੱਭੋ|ਦਿਖਾਓ|ਖੋਲ੍ਹੋ|ਦੱਸੋ)[.,!?]*\s*$"
            r"|^(?:(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ))\s*[,:]?\s*)?(?:mainu\s+|ਮੈਨੂੰ\s+)?(?P<query3>.+?)\s*(?:di\s+|da\s+|de\s+|ਦੀ\s+|ਦਾ\s+|ਦੇ\s+|ਵਾਲੀ\s+|ਵਾਲਾ\s+|ਵਾਲੇ\s+)?(?:reference\s+image|ref\s+image|image|photo|tasveer|pic|picture|ਇਮੇਜ|ਫੋਟੋ|ਤਸਵੀਰ)\s+(?:ਫਾਈਂਡ\s+ਕਰਕੇ\s+ਕੱਢ\s+ਕੇ\s+ਦਵੋ|ਕੱਢੋ|ਲੱਭੋ|ਦਿਖਾਓ|ਖੋਲ੍ਹੋ|ਫਾਈਂਡ\s+ਕਰੋ)[.,!?]*\s*$"
            r"|^(?:(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ))\s*[,:]?\s*)?(?:mainu\s+|ਮੈਨੂੰ\s+)?(?:ਕੋਈ\s+)?(?:reference\s+image|ref\s+image|image|photo|tasveer|pic|picture|ਇਮੇਜ|ਫੋਟੋ|ਤਸਵੀਰ)\s+(?:ਕੱਢੋ|ਲੱਭੋ|ਦਿਖਾਓ|ਖੋਲ੍ਹੋ)[.,!?]*\s*$"
            r"|^(?:(?:cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ))\s*[,:]?\s*)?(?P<query4>.+?)\s+(?:di\s+|da\s+|de\s+|ਦੀ\s+|ਦਾ\s+|ਦੇ\s+|ਵਾਲੀ\s+)?(?:reference\s+image|ref\s+image|image|photo|tasveer|pic|picture|ਇਮੇਜ|ਫੋਟੋ|ਤਸਵੀਰ)[.,!?]*\s*$"
            r")",
            re.IGNORECASE,
        ),
        handle=_handle_find_image,
        description='"find image <name>", "<name> photo dikhao", "ਸਾਈਬਰ ਸਿੰਘ ਦੀ reference image desktop ਤੋਂ ਲੱਭੋ" — searches laptop image index with Gurmukhi transliteration and opens top match.',
    ),
    Command(
        name="whatsapp_send_this_image",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"(?:ਇਹ\s+ਇਮੇਜ|ਇਹ\s+ਫਾਈਲ|ਇਹ\s+ਫੋਟੋ)\s+(?P<target>[a-zA-Z0-9_\+\s]+?)\s+(?:ਵਟਸਐਪ|whatsapp)(?:\s+ਨੰਬਰ\s+ਤੇ|\s+ਤੇ|\s+ਨੂੰ)?\s*(?:ਸੈਂਡ\s+ਕਰੋ|send\s+karo|bhejo|ਕਰੋ)"
            r"|\b(?:send|whatsapp)\s+this\s+(?:image|photo|file)\s+to\s+(?P<target2>[a-zA-Z0-9_\+\s]+?)(?:\s+(?:on|via)\s+whatsapp|\s+number)?"
            r"|\bwhatsapp\s+te\s+(?P<target3>[a-zA-Z0-9_\+\s]+?)\s+nu\s+eh\s+(?:image|photo|file)\s+bhejo\b"
            r"|\beh\s+(?:image|photo|file)\s+(?P<target5>[a-zA-Z0-9_\+\s]+?)\s+nu\s+whatsapp\s+karo\b",
            re.IGNORECASE,
        ),
        handle=_handle_whatsapp_send_this_image,
        description='"ਇਹ ਇਮੇਜ <number> ਵਟਸਐਪ ਨੰਬਰ ਤੇ ਸੈਂਡ ਕਰੋ", "send this image to <name> on whatsapp" — copies active image to clipboard and opens WhatsApp Web.',
    ),
    Command(
        name="whatsapp_send_named_media",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bwhatsapp\s+te\s+(?P<target>[a-zA-Z0-9_\+\s]+?)\s+nu\s+(?P<query>(?!(?:eh|this)\b).+?)\s+(?:photo|image|file|tasveer|ਫ਼ੋਟੋ|ਇਮੇਜ|ਫਾਈਲ)\s+bhejo\b"
            r"|\bsend\s+(?P<query2>(?!(?:this|eh)\b).+?)\s+(?:photo|image|file)\s+to\s+(?P<target2>[a-zA-Z0-9_\+\s]+?)(?:\s+(?:on|via)\s+whatsapp|\s+number)?\b",
            re.IGNORECASE,
        ),
        handle=_handle_whatsapp_send_named_media,
        description='"whatsapp te <name/number> nu <file> photo bhejo" — searches media, copies to clipboard and opens WhatsApp Web.',
    ),
    # --- Cyber Live Google Search & Spoken Summarizer ---
    Command(
        name="live_web_search_and_summarize",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"(?:(?:ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ)|cyber(?!\s+singh\b))\s*[,:]?\s*)?(?:ਗੂਗਲ\s+(?:ਚ\s+ਜਾਓ|ਤੇ)\s+)?(?P<q1>.+?)\s+"
            r"(?:ਸਰਚ\s+ਕਰੋ\s+ਤੇ\s+ਮੈਨੂੰ\s+ਦੱਸੋ\s+ਇਸਦਾ\s+ਕੀ\s+ਰਿਜ਼ਲਟ\s+ਆਇਆ(?:\s+ਵਾ)?|ਸਰਚ\s+ਕਰਕੇ\s+ਦੱਸੋ|ਬਾਰੇ\s+ਸਰਚ\s+ਕਰਕੇ\s+ਦੱਸੋ)"
            r"|(?:search\s+google\s+for|search\s+for|search\s+the\s+web\s+for|google\s+te\s+search\s+karo)\s+(?P<q2>.+?)(?:\s+(?:and\s+tell\s+me.*|te\s+result\s+dasso|te\s+dasso(?:\s+ki\s+result\s+aaya)?))$"
            r"|(?:google\s+te\s+|ਗੂਗਲ\s+ਤੇ\s+)(?P<q3>.+?)\s+search\s+karo(?:\s+(?:te\s+dasso|te\s+result\s+dasso|ਤੇ\s+ਦੱਸੋ))"
            r"|^(?:search\s+for|search)\s+(?P<q4>.+?)\s+(?:and\s+tell\s+me\s+(?:the\s+)?result|and\s+tell\s+me\s+what\s+came\s+up)\s*$",
            re.IGNORECASE,
        ),
        handle=_handle_live_web_search_and_summarize,
        description='"ਸਾਈਬਰ ਗੂਗਲ ਚ ਜਾਓ <query> ਸਰਚ ਕਰੋ ਤੇ ਮੈਨੂੰ ਦੱਸੋ ਇਸਦਾ ਕੀ ਰਿਜ਼ਲਟ ਆਇਆ" — fetches real-time web search results, opens Google in Chrome, and speaks a Gurmukhi Punjabi summary aloud.',
        keep_case=True,
    ),
    # --- Cyber Phase 7: Google Calendar ---
    Command(
        name="calendar_events",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bcalendar\s+(?:events?|vekh|dekh|check|padh|dikhaa)\b"
            r"|\b(?:agle|upcoming|next)\s+(?:events?|meetings?)\b"
            r"|\bcalendar\s+(?:vich\s+)?ki\s+aa\b"
            r"|\b(?:my|mere)\s+(?:events?|meetings?)\b"
            r"|\bschedule\s+(?:vekh|dekh|check|dikhaa|show)\b"
            r"|\b(?:show|list)\s+(?:my\s+)?(?:events?|calendar|schedule|meetings?)\b"
        ),
        handle=_handle_calendar_events,
        description='"calendar events", "agle events", "show my schedule", "calendar vekh" — lists upcoming events.',
    ),
    Command(
        name="calendar_today",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bajj\s+(?:da\s+)?(?:schedule|calendar|events?|meetings?|agenda)\b"
            r"|\b(?:today|aaj)\s*(?:\'?s)?\s+(?:schedule|calendar|events?|meetings?|agenda)\b"
            r"|\bcalendar\s+(?:ajj|today)\b"
            r"|\bajj\s+ki\s+aa\s+calendar\s+vich\b"
            r"|\bwhat\s*(?:\'?s)?\s+(?:on\s+)?(?:my\s+)?(?:schedule|calendar|agenda)\s+today\b"
        ),
        handle=_handle_calendar_today,
        description='"ajj da schedule", "today\'s calendar", "ajj ki aa" — shows today\'s events.',
    ),
    Command(
        name="calendar_create",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bcalendar\s+(?:vich\s+)?(?:event\s+)?(?:bana|add|create)\s+(?P<text>.+)$"
            r"|\b(?:event|meeting)\s+(?:bana|add|create|schedule)\s+(?P<text2>.+)$"
            r"|\bschedule\s+(?:a\s+)?(?:meeting|event)\s+(?P<text3>.+)$"
            r"|\bcreate\s+(?:an?\s+)?(?:event|meeting)\s+(?P<text4>.+)$"
        ),
        handle=_handle_calendar_create,
        description='"calendar vich event bana Meeting tomorrow 3pm", "schedule meeting..." — creates an event.',
    ),
    # --- YouTube search (voice fix 2026-09-25) ---
    # Real log: "Cyber YouTube te Cyber Singh search karo" searched Google
    # for "karo". Any "search/labh" phrase that names YouTube now opens
    # YouTube's own results page for the spoken query. Placed before the
    # Spotify and generic search commands so neither can take it.
    Command(
        name="youtube_search",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b" + _YT_ON + r"\s+(?P<yt_q1>.+?)\s+(?:nu\s+)?" + _SEARCH_VERB + _KAR_SUFFIX + r"\s*$"
            r"|^(?P<yt_q2>.+?)\s+(?:nu\s+)?" + _YT_ON + r"\s+" + _SEARCH_VERB + _KAR_SUFFIX + r"\s*$"
            r"|\bsearch(?:\s+for)?\s+(?P<yt_q3>.+?)\s+(?:on|in)\s+youtube\s*$"
            r"|\byoutube\s+(?:te\s+|pe\s+|par\s+)?search\s+(?:for\s+)?(?P<yt_q4>.+)$"
            r"|\b" + _YT_ON + r"\s+(?P<yt_q5>.+?)\s+" + _PLAY_VERB + _KAR_SUFFIX + r"\s*$"
            r"|^(?P<yt_q6>.+?)\s+" + _YT_ON + r"\s+" + _PLAY_VERB + _KAR_SUFFIX + r"\s*$"
            r"|\bplay\s+(?P<yt_q7>.+?)\s+on\s+youtube\s*$"
        ),
        handle=_handle_youtube_search,
        description='"YouTube te <X> search karo", "<X> YouTube te labh", "search <X> on YouTube" — opens YouTube search results for X.',
    ),
    # --- Cyber Phase 8: Spotify Control ---
    Command(
        name="spotify_current",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify|gaana|song|track)\s+(?:ki\s+chal|kihda|konsa|kera)\b"
            r"|\b(?:ki|kera|konsa)\s+(?:gaana|song|track)\s+chal\s+reha\b"
            r"|\b(?:what|which)\s+(?:song|track)\s+(?:is\s+)?playing\b"
            r"|\bcurrently?\s+playing\b"
            r"|\bnow\s+playing\b"
            r"|\bspotify\s+(?:status|info)\b"
        ),
        handle=_handle_spotify_current,
        description='"ki gaana chal reha", "now playing", "spotify status" — shows current track.',
    ),
    Command(
        name="spotify_play",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify|gaana|music)\s+(?:chalaa|play|resume|start)\s*(?:kar|karo)?\b"
            r"|\b(?:play|resume)\s+(?:spotify|music|gaana)\b"
            r"|\bmusic\s+(?:chalaa|on\s+kar|shuru)\b"
        ),
        handle=_handle_spotify_play,
        description='"spotify play", "gaana chalaa", "resume music" — resumes playback.',
    ),
    Command(
        name="spotify_pause",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify|gaana|music)\s+(?:pause|rok|band|stop|ruk)\s*(?:kar|karo)?\b"
            r"|\b(?:pause|stop)\s+(?:spotify|music|gaana)\b"
            r"|\bmusic\s+(?:band|off)\s*(?:kar|karo)?\b"
        ),
        handle=_handle_spotify_pause,
        description='"spotify pause", "gaana rok", "stop music" — pauses playback.',
    ),
    Command(
        name="spotify_next",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify\s+)?(?:next|agla|skip)\s+(?:track|gaana|song)?\b"
            r"|\b(?:agla|next)\s+(?:gaana|track|song)\b"
            r"|\bskip\s+(?:this\s+)?(?:song|track|gaana)?\b"
            r"|\bgaana\s+skip\s*(?:kar|karo)?\b"
        ),
        handle=_handle_spotify_next,
        description='"next gaana", "skip", "agla track" — skips to next track.',
    ),
    Command(
        name="spotify_previous",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify\s+)?(?:previous|pichla|back)\s+(?:track|gaana|song)?\b"
            r"|\b(?:pichla|previous)\s+(?:gaana|track|song)\b"
            r"|\bgo\s+back\s+(?:a\s+)?(?:track|song)\b"
        ),
        handle=_handle_spotify_previous,
        description='"pichla gaana", "previous track" — goes to previous track.',
    ),
    Command(
        name="spotify_search_play",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify\s+te\s+)?(?P<query>.+?)\s+(?:chalaa|laa|play)\s*(?:kar|karo|do)?\s*$"
            r"|\bplay\s+(?P<query2>.+?)\s+(?:on\s+)?spotify\b"
            r"|\bspotify\s+(?:te\s+)?play\s+(?P<query3>.+)$"
        ),
        handle=_handle_spotify_search_play,
        description='"Arijit Singh chalaa", "play Shape of You on spotify" — searches and plays.',
    ),
    Command(
        name="spotify_volume",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            # "spotify" is REQUIRED: plain "volume 50" is the SYSTEM volume
            # (volume_set). The old optional "spotify" swallowed it.
            r"\bspotify\s+(?:da\s+|di\s+)?volume\s+(?:set\s+)?(?:to\s+)?(?P<vol>\d+)\s*%?"
            r"|\bset\s+spotify\s+volume\s+(?:to\s+)?(?P<vol2>\d+)\s*%?"
        ),
        handle=_handle_spotify_volume,
        description='"spotify volume 70", "spotify da volume 50" — sets Spotify volume.',
    ),
    Command(
        name="spotify_recent",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:spotify\s+)?(?:recently?\s+played|pichle\s+gaane|history)\b"
            r"|\b(?:last|pichle)\s+(?:played\s+)?(?:songs?|tracks?|gaane)\b"
        ),
        handle=_handle_spotify_recent,
        description='"recently played", "pichle gaane" — shows recently played tracks.',
    ),
    Command(
        name="spotify_connection",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bspotify\s+(?:connection|connected|check)\b"
            r"|\bspotify\s+(?:chal|kaam\s+kar)\s+reha\b"
        ),
        handle=_handle_spotify_status,
        description='"spotify connection" — checks Spotify API connection status.',
    ),
    # --- Cyber Phase 9: WhatsApp ---
    Command(
        name="whatsapp_send",
        permission=PermissionLevel.CONFIRM_REQUIRED,  # sends as the user: Cyber asks first
        pattern=re.compile(
            r"\bwhatsapp\s+(?:bhej|send)\s+(?P<to>\+?\d[\d\s-]+)\s+(?P<msg>.+)$"
            r"|\bsend\s+whatsapp\s+(?:to\s+)?(?P<to2>\+?\d[\d\s-]+)\s+(?P<msg2>.+)$"
        ),
        handle=_handle_whatsapp_send,
        description='"whatsapp bhej +919876543210 hello ji", "send whatsapp to..." — sends WhatsApp message.',
    ),
    Command(
        name="whatsapp_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bwhatsapp\s+(?:status|connection|connected|check)\b"
            r"|\bwhatsapp\s+(?:chal|kaam\s+kar)\s+reha\b"
        ),
        handle=_handle_whatsapp_status,
        description='"whatsapp status" — checks WhatsApp API connection.',
    ),
    # --- Cyber Phase 10: System Automation ---
    Command(
        name="scheduler_list",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            # "schedule task <details>" is scheduler_create; list only when
            # nothing (or just a "show" word) follows.
            r"\bscheduled\s+(?:tasks?|list)\b"
            r"|\bschedule\s+(?:tasks?|list)\s*(?:vekh|dikhaa|dikhao|dasso|check)?\s*$"
            r"|\bschedul(?:ed|e)\s+(?:vekh|dikhaa)\b"
            r"|\b(?:mere|my)\s+(?:scheduled\s+)?tasks?\b"
            r"|\btask\s+list\b"
            r"|\bschedule\s+(?:ki\s+aa|check)\b"
        ),
        handle=_handle_scheduler_list,
        description='"scheduled tasks", "task list", "schedule check" — lists scheduled tasks.',
    ),
    Command(
        name="scheduler_create",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bschedule\s+(?:task\s+)?(?P<detail>.+)$"
            r"|\btask\s+(?:bana|create|add)\s+(?P<detail2>.+)$"
        ),
        handle=_handle_scheduler_create,
        description='"schedule task reminder at 9am email check", "schedule every 30 min status" — creates a task.',
    ),
    Command(
        name="scheduler_cancel",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:task|schedule)\s+(?:cancel|delete|hataa)\s+(?P<id>\w+)\b"
            r"|\bcancel\s+task\s+(?P<id2>\w+)\b"
        ),
        handle=_handle_scheduler_cancel,
        description='"task cancel abc123", "cancel task xyz" — cancels a scheduled task.',
    ),
    Command(
        name="scheduler_start",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bscheduler\s+(?:start|shuru|on|chalaa)\s*(?:kar|karo)?\b"
            r"|\bstart\s+scheduler\b"
        ),
        handle=_handle_scheduler_start,
        description='"scheduler start", "scheduler chalaa" — starts the task scheduler.',
    ),
    Command(
        name="scheduler_stop",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bscheduler\s+(?:stop|band|off|ruk)\s*(?:kar|karo)?\b"
            r"|\bstop\s+scheduler\b"
        ),
        handle=_handle_scheduler_stop,
        description='"scheduler stop", "scheduler band kar" — stops the task scheduler.',
    ),
    Command(
        name="focus_stop",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bfocus\s*(?:mode|lock)?\s*(?:off|band|khatam|stop|end)\b"
            r"|\bstand\s+down\b"
            r"|\bfocus\s*(?:mode|lock)?\s*(?:band|khatam)\s*kar\b"
            r"|\bdhyan\s*lock\s*(?:off|band|hata)\b"
        ),
        handle=_handle_focus_stop,
        description='"focus off" / "stand down" / "focus band kar" - ends the focus session and reports drifts.',
    ),
    Command(
        name="focus_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bfocus\s*(?:mode|lock)?\s*status\b"
            r"|\bkinne\s+drift\b"
            r"|\bdrift\s+count\b"
            r"|\bfocus\s+kinna\s+(?:time|chir)\b"
        ),
        handle=_handle_focus_status,
        description='"focus status" / "kinne drift" - reports time on target and drift count.',
    ),
    Command(
        name="focus_start",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bfocus\s*(?:mode|lock)\b(?:[^0-9]{0,20}(?P<minutes>\d{1,3}))?"
            r"|\block\s+(?:on\s+this|on|this)\s+(?:tab|screen|window)\b(?:[^0-9]{0,20}(?P<minutes2>\d{1,3}))?"
            r"|\bdhyan\s+lock\b"
            r"|\bfocus\s+kar\b"
        ),
        handle=_handle_focus_start,
        description='"focus mode 30 minutes" / "lock this tab" / "dhyan lock" - locks onto the current window and calls out drift.',
    ),
    Command(
        name="open_chrome",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:google\s+)?chrome(?:\s+browser)?\b"
            r"|\b(?:google\s+)?chrome" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_chrome,
        description='"open/launch/start Chrome", or "Chrome kholo"/"Chrome open karo"/"Chrome chalao" — launches the configured browser.',
    ),
    Command(
        name="open_youtube",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?youtube\b"
            r"|\byoutube" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_youtube,
        description='"open/launch/start YouTube", or "YouTube kholo" — opens youtube.com in the default browser.',
    ),
    Command(
        name="open_downloads",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?downloads?(?:\s+folder)?\b"
            r"|\bdownloads?(?:\s+folder)?" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_downloads,
        description='"open Downloads", or "Downloads kholo" — opens the Downloads folder in Explorer.',
    ),
    Command(
        name="open_vscode",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:vs\s*code|visual\s+studio\s+code|vscode)\b"
            r"|\b(?:vs\s*code|visual\s+studio\s+code|vscode)" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_vscode,
        description='"open/launch/start VS Code", or "VS Code kholo" — launches Visual Studio Code.',
    ),
    Command(
        name="open_notepad",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?notepad\b"
            r"|\bnotepad" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_notepad,
        description='"open/launch/start Notepad", or "Notepad kholo" — launches Notepad.',
    ),
    Command(
        name="open_calculator",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?calculator\b"
            r"|\bcalculator" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_calculator,
        description='"open/launch/start Calculator", or "Calculator kholo" — launches Calculator.',
    ),
    Command(
        name="open_file_explorer",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:file\s+)?explorer\b"
            r"|\b(?:file\s+)?explorer" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_file_explorer,
        description='"open/launch/start File Explorer", or "Explorer kholo" — launches File Explorer.',
    ),
    Command(
        name="open_terminal",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:windows\s+)?terminal\b"
            r"|\b(?:windows\s+)?terminal" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_terminal,
        description='"open/launch/start Terminal", or "Terminal kholo" — launches Windows Terminal.',
    ),
    Command(
        name="open_settings",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?settings\b"
            r"|\bsettings" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_settings,
        description='"open/launch/start Settings", or "Settings kholo" — launches the Windows Settings app.',
    ),
    Command(
        name="tell_time",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:whats the time|what is the time|tell me the (?:current )?time|current time"
            r"|time\s+dass|time\s+ki\s+aa)\b"
        ),
        handle=_handle_tell_time,
        description='"what\'s the time" / "tell me the current time" / "Time dass" / "Time ki aa".',
    ),
    Command(
        # Unchanged regex on purpose: .search() already matches "system
        # status" as a substring regardless of trailing words, so "System
        # status dass" ("dass" = Punjabi "tell") already matches this
        # exact pattern without any change -- verified by
        # test_hinglish_system_status_dass_already_matches below.
        name="system_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bsystem status\b"),
        handle=_handle_system_status,
        description='"system status" / "System status dass" — speaks CPU/RAM/disk/battery.',
    ),
    Command(
        # Unchanged regex on purpose: the trailing group is already
        # optional, so .search() matches the bare word "battery" as a
        # substring regardless of what follows -- "Battery kinne percent
        # aa" ("kinne percent aa" = Punjabi "how many percent is")
        # already matches this exact pattern without any change --
        # verified by test_hinglish_battery_kinne_percent_aa_already_
        # matches below.
        name="battery_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bbattery(?:\s+(?:status|level|percentage))?\b"),
        handle=_handle_battery_status,
        description='"battery status" / "Battery kinne percent aa" — speaks battery percent and charging state.',
    ),
    Command(
        name="resource_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:cpu|ram|memory|storage|disk|resource)\s+status\b"),
        handle=_handle_resource_status,
        description='"CPU status" / "RAM status" / "storage status" — speaks CPU/RAM/storage usage (no battery).',
    ),
    Command(
        name="open_drive",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"^(?=.*(?:\b(?:open|kholo|khol|launch|chalao)\b|ਖੋਲ੍ਹ|खोल))"
            r".*?(?<![a-z0-9])(?:(?P<gdrive>google\s*drive|gdrive)|(?P<letter>[a-z])\s*(?:drive|ਡਰਾਈਵ|ड्राइव))(?![a-z0-9])",
            re.IGNORECASE,
        ),
        handle=_handle_open_drive,
        description='"E drive open karo", "mere laptop di D drive kholo", "open Google Drive" — opens a drive in Explorer (or Google Drive in Chrome).',
    ),
    Command(
        name="open_url",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            # English named sites
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:website\s+)?(?P<named_site>"
            r"(?:facebook|fb|instagram|insta|gmail|google|(?:my\s+)?e-?mail|whatsapp\s*(?:web)?|github|tradingview|trading\s+view|"
            r"twitter|x|linkedin|behance|beacons|my\s+website|meri\s+website|my\s+portfolio|mera\s+portfolio|"
            r"portfolio|personal\s+website|cybersingh(?:\.in)?))\b"
            # Punjabi/Hinglish named sites (excluding those mapped to browser_navigate like google/github/gmail)
            r"|(?P<named_site_hi>"
            r"(?:facebook|fb|instagram|insta|gmail|google|(?:meri\s+|my\s+)?e-?mail|whatsapp\s*(?:web)?|tradingview|trading\s+view|"
            r"twitter|x|linkedin|behance|beacons|my\s+website|meri\s+website|my\s+portfolio|mera\s+portfolio|"
            r"portfolio|personal\s+website|cybersingh(?:\.in)?))\s*(?:nu\s+)?(?:kholo|khol\s+de|khol|chalao|open\s+karo)\b"
            # Generic domain English
            r"|\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:website\s+)?"
            r"(?P<url>(?:https?://)?(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}(?::\d+)?(?:/[^\s]*)?)\b"
            # Generic domain Punjabi/Hinglish
            r"|(?P<url_hi>(?:https?://)?(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}(?::\d+)?(?:/[^\s]*)?)"
            r"\s*(?:nu\s+)?(?:kholo|khol\s+de|khol|chalao|open\s+karo)\b"
            # Explicit 'website <domain>' prefix in Punjabi
            r"|\bwebsite\s+(?P<url_hi2>(?:https?://)?(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}(?::\d+)?(?:/[^\s]*)?)"
            r"\s*(?:nu\s+)?(?:kholo|khol\s+de|khol|chalao|open\s+karo)\b"
            # Blocked schemes / security
            r"|\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:website\s+)?(?P<blocked_scheme>(?:javascript|file|data|vbscript|about):[^\s]*)\b"
            # Invalid domain with explicit open website
            r"|\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?website\s+(?P<bad_site>(?!(?:the\s+)?(?:chrome|youtube|downloads|vs\s*code|visual\s+studio\s+code|vscode|notepad|calculator|file\s+explorer|explorer|terminal|settings|browser|automated\s+browser|automation\s+browser|project|file|spotify|chatgpt|fiverr|davinci|cyber\s+singh\s+(?:source\s+)?folder)\b)[a-zA-Z0-9_\-]+)\b"
            # Invalid domain without dot
            r"|\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?P<bare_invalid>not[\s_]+a[\s_]+domain)\b",
            re.IGNORECASE,
        ),
        handle=_handle_open_url,
        description='"open/launch/start <website>" — opens any website, social destination, or generic domain with Gurmukhi confirmation.',
    ),
    Command(
        name="about_cyber_singh",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"(?:(?:who|what)\s+is\s+cyber\s+singh|tell\s+me\s+about\s+cyber\s+singh|about\s+cyber\s+singh|cyber\s+singh\s+(?:de\s+)?ba+re(?:\s+ki\s+pata|\s+dasso|\s+dass|\s+das)?|cyber\s+singh\s+(?:kaun|ki)\s+(?:hai|aa|hunda)|ਸਾਈਬਰ\s*ਸਿੰਘ\s*(?:ਦੇ\s*)?ਬਾਰੇ(?:\s*ਕੀ\s*ਪਤਾ(?:\s*ਵਾ|\s*ਹੈ)?|\s*ਦੱਸੋ|\s*ਦੱਸ)?|ਸਾਈਬਰ\s*ਸਿੰਘ\s*ਕੌਣ\s*ਹੈ|साइबर\s*सिंह\s*के\s*बारे\s*में(?:\s*क्या\s*पता\s*है|\s*बताओ)?|साइबर\s*सिंह\s*कौन\s*है)",
            re.IGNORECASE,
        ),
        handle=_handle_about_cyber_singh,
        description='"who is cyber singh", "ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਕੀ ਪਤਾ" — explains the Cyber Singh sci-fi universe and digital creator brand in Gurmukhi.',
    ),
    Command(
        name="user_social_media",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"(?:(?:my|mere|mera|meri)\s+social\s+media(?:\s+ba+re(?:\s+ki\s+pata|\s+dasso|\s+dass|\s+das)?)?|mere\s+accounts|mere\s+links|what\s+do\s+you\s+know\s+about\s+my\s+social\s+media"
            r"|(?:ਤੁਹਾਨੂੰ\s+)?(?:ਮੇਰੇ|ਮੇਰਾ|ਮੇਰੀ)\s*ਸੋਸ਼ਲ\s*ਮੀਡੀਆ(?:\s*ਬਾਰੇ(?:\s*ਕੀ[\s\-]*ਕੀ\s*ਪਤਾ(?:\s*ਵਾ|\s*ਏ|\s*ਹੈ)?|\s*ਕੀ\s*ਪਤਾ(?:\s*ਵਾ|\s*ਏ|\s*ਹੈ)?|\s*ਦੱਸੋ|\s*ਦੱਸ)?)?"
            r"|(?:ਮੇਰੇ|ਮੇਰਾ|ਮੇਰੀ)\s*ਸੋਸ਼ਲ\s*ਮੀਡੀਆ(?:\s*ਬਾਰੇ(?:\s*ਕੀ[\s\-]*ਕੀ\s*ਪਤਾ(?:\s*ਵਾ|\s*ਏ|\s*ਹੈ)?|\s*ਕੀ\s*ਪਤਾ(?:\s*ਵਾ|\s*ਏ|\s*ਹੈ)?|\s*ਦੱਸੋ|\s*ਦੱਸ)?)?"
            r"|(?:ਮੇਰੇ|ਮੇਰਾ|ਮੇਰੀ)\s*ਅਕਾਊਂਟਸ?|(?:ਮੇਰੇ|ਮੇਰਾ|ਮੇਰੀ)\s*ਲਿੰਕਸ?"
            r"|(?:ਮੇਰੀਆਂ|ਮੇਰੇ|ਸਾਰੀਆਂ)\s*ਆਈਡੀਆਂ(?:\s*ਦੱਸੋ|\s*ਬਾਰੇ\s*ਦੱਸੋ)?"
            r"|(?:मेरियां|ਮੇਰੀਆਂ|ਕੁੱਲ|ਟੋਟਲ|total|ਸਾਰੀਆਂ)\s*(?:total\s+)?(?:ਕਿੰਨੀਆਂ|ਕਿੰਨੇ|किन्नियां|कितनी|कितने)?\s*(?:social\s*media|ਸੋਸ਼ਲ\s*ਮੀਡੀਆ|सोशल\s*मीडिया)?\s*(?:ਦੀਆਂ|ਦੇ|ਦਿਆਂ|दियां|के)?\s*(?:IDs|ids|ਆਈਡੀਆਂ|आईडी|accounts|ਅਕਾਊਂਟ|अकाउंट)(?:\s*ਆ|\s*ਆਂ|\s*ਹੈ|\s*ਨੇ|\s*ਹਨ)?"
            r"|(?:मेरे|मेरा|मेरी)\s*सोशल\s*मीडिया(?:\s*के\s*बारे\s*में(?:\s*क्या\s*पता\s*है|\s*बताओ)?)?|(?:मेरे|मेरा|मेरी)\s*अकाउंट्स?"
            # "Fiverr kholo" / "open fiverr" is a site-open, not an accounts question.
            r"|^(?!.*\b(?:open|kholo|khol|launch|chalao)\b).*?\b(?:promptbase|fiverr|replit|facebook\s+pages?|instagram\s+accounts?)\s*(?:bare|dasso|kinne|details|ਦੱਸੋ)?"
            r"|(?:instagram|facebook|youtube)\s+de\s+kinne\s+(?:accounts|pages|channels)"
            r"|(?:ਇੰਸਟਾਗ੍ਰਾਮ|ਫੇਸਬੁੱਕ|ਯੂਟਿਊਬ)\s+ਦੇ\s+ਕਿੰਨੇ\s+(?:ਅਕਾਊਂਟ|ਪੇਜ|ਚੈਨਲ))",
            re.IGNORECASE,
        ),
        handle=_handle_user_social_media,
        description='"my social media", "साइबर, मेरियां total किन्नियां social media दियां IDs आं" — lists Manjot Singh\'s complete connected social accounts and notebook registry in Gurmukhi.',
    ),
    # ------------------- Phase 6: browser automation -------------------
    # Appended after every Phase 1-5 command so none of their matching
    # behavior/order changes. These trigger phrases ("go to"/"navigate
    # to"/"search for"/"scroll"/"page info"/"the browser") are distinct
    # from every phrase above (none of which use those words), so there
    # is no overlap with "open chrome"/"open <url>"/etc.
    Command(
        name="browser_open",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(?:automated\s+|automation\s+)?browser\b"
            r"|\bbrowser" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_browser_open,
        description='"open/launch/start the browser", or "browser kholo" — starts CYBER AI\'s own automated (Playwright) browser session, separate from opening Chrome.',
    ),
    Command(
        name="browser_close",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bclose\s+(?:the\s+)?(?:automated\s+|automation\s+)?browser\b"),
        handle=_handle_browser_close,
        description='"close the browser" — closes CYBER AI\'s automated browser session.',
    ),
    Command(
        name="browser_navigate",
        permission=PermissionLevel.LOW_RISK,
        # target2's word list is a closed vocabulary matching
        # app.browser.tools.BROWSER_SITE_ALLOWLIST's own keys (minus
        # "youtube", already claimed by the earlier, more specific
        # open_youtube command -- so this branch is never reached for
        # it, harmlessly) -- resolve_allowed_url() remains the one real
        # security authority either way; this is just routing.
        pattern=re.compile(
            r"\b(?:go to|navigate to)\s+(?:the\s+)?(?P<target>[a-z0-9][a-z0-9\-\.]*)\b"
            r"|\b(?P<target2>google|wikipedia|github|gmail|maps|amazon|fiverr)" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_browser_navigate,
        description='"go to/navigate to <allowlisted site>", or "Fiverr kholo"/"Google kholo" — navigates CYBER AI\'s automated browser to an allowlisted site.',
    ),
    Command(
        name="browser_search",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"^(?P<pre_query>.+?)\s+(?:nu\s+)?(?:search|google)" + _KAR_SUFFIX + r"\s*$"
            r"|\bsearch(?:\s+for)?\s+(?P<query>.+)$"
            r"|^(?:cyber\s+)?(?P<labh_query>.+?)\s+(?:nu\s+)?(?:labh|labho)\b"
            r"|^(?:cyber\s+)?find\s+(?P<find_query>.+)$"
        ),
        handle=_handle_browser_search,
        description='"search for <query>" — searches Google in automated browser, or searches Cyber Singh knowledge base ("labh").',
    ),
    Command(
        name="browser_read_page",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bread\s+(?:the\s+|this\s+)?page\b"
            r"|\bwhat\s+does\s+the\s+page\s+say\b"
            r"|^(?:cyber\s+)?eh\s+page\s+check\s+karo\b"
            r"|^(?:cyber\s+)?check\s+this\s+page\b"
        ),
        handle=_handle_browser_read_page,
        description='"read the page" / "what does the page say" / "Cyber eh page check karo" — reads back current automated-browser page text.',
    ),
    Command(
        name="browser_scroll_down",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bscroll\s+down\b"),
        handle=_handle_browser_scroll_down,
        description='"scroll down" — scrolls the automated browser page down.',
    ),
    Command(
        name="browser_scroll_up",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bscroll\s+up\b"),
        handle=_handle_browser_scroll_up,
        description='"scroll up" — scrolls the automated browser page up.',
    ),
    Command(
        name="browser_get_info",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bpage info\b|\bwhat page is this\b|\bwhat site is this\b|\bcurrent url\b|\bcurrent page\b"
        ),
        handle=_handle_browser_get_info,
        description='"page info" / "what page is this" — speaks the current automated-browser page\'s title and URL.',
    ),
    # ------------------- Phase 7: file management -------------------
    # Appended after every Phase 1-6 command so none of their matching
    # behavior/order changes. Trigger words ("create", "list", "move",
    # "file"/"folder") are distinct from every phrase above -- in
    # particular "read file X in Y" requires the literal word "file",
    # so it never matches browser_read_page's "read the page"/"read
    # this page", and "list"/"move" aren't used by any earlier pattern.
    Command(
        name="file_create_folder",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bcreate\s+(?:a\s+|an\s+)?(?:new\s+)?folder\s+(?:called\s+|named\s+)?"
            r"(?P<name>.+?)\s+in\s+(?:my\s+|the\s+)?(?P<location>[a-z0-9][a-z0-9\-_]*)\b"
        ),
        handle=_handle_file_create_folder,
        description='"create a folder called <name> in <approved folder>" — creates a new, empty folder.',
    ),
    Command(
        name="file_create",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bcreate\s+(?:a\s+|an\s+)?(?:new\s+)?file\s+(?:called\s+|named\s+)?"
            r"(?P<name>.+?)\s+in\s+(?:my\s+|the\s+)?(?P<location>[a-z0-9][a-z0-9\-_]*)\b"
        ),
        handle=_handle_file_create,
        description='"create a file called <name> in <approved folder>" — creates a new, empty file.',
    ),
    Command(
        name="file_list",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:list\s+(?:the\s+)?files?\s+in|what\s+files\s+are\s+in|whats\s+in)"
            r"\s+(?:my\s+|the\s+)?(?P<location>[a-z0-9][a-z0-9\-_]*)\b"
        ),
        handle=_handle_file_list,
        description='"list files in <approved folder>" / "what\'s in <approved folder>" — speaks that folder\'s contents.',
    ),
    Command(
        name="file_read",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bread\s+(?:the\s+)?file\s+(?P<name>.+?)\s+in\s+(?:my\s+|the\s+)?(?P<location>[a-z0-9][a-z0-9\-_]*)\b"
        ),
        handle=_handle_file_read,
        description='"read file <name> in <approved folder>" — reads a text file\'s contents back.',
    ),
    Command(
        name="file_move",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bmove\s+(?:the\s+)?(?:file\s+)?(?P<name>.+?)\s+from\s+"
            r"(?:my\s+|the\s+)?(?P<source>[a-z0-9][a-z0-9\-_]*)\s+to\s+(?:my\s+|the\s+)?(?P<dest>[a-z0-9][a-z0-9\-_]*)\b"
        ),
        handle=_handle_file_move,
        description='"move <name> from <approved folder> to <approved folder>" — relocates a file between approved folders.',
    ),
    # ------------------- Phase 8: coding assistant -------------------
    # Appended after every Phase 1-7 command so none of their matching
    # behavior/order changes. Trigger words ("open project", "git
    # status", "git pull", "run tests", "run the build") are distinct
    # from every phrase above -- "git status"/"git pull" share no
    # literal words with "system status"/"battery status", and "open
    # project X in VS Code" requires the literal word "project" so it
    # can never match Phase 5's plain "open VS Code".
    Command(
        name="automation_open_vscode",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bopen\s+project\s+(?P<project>[a-z0-9][a-z0-9\-_.]*)\s+in\s+"
            r"(?:vs\s*code|visual\s+studio\s+code|vscode)\b"
        ),
        handle=_handle_automation_open_vscode,
        description='"open project <name> in VS Code" — opens an approved project folder in Visual Studio Code.',
    ),
    Command(
        name="automation_git_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bgit\s+status\s+(?:for|of)\s+(?P<project>[a-z0-9][a-z0-9\-_.]*)\b"
        ),
        handle=_handle_automation_git_status,
        description='"git status for <project>" — speaks that project\'s git status.',
    ),
    Command(
        name="automation_git_pull",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bgit\s+pull\s+(?:for|of)\s+(?P<project>[a-z0-9][a-z0-9\-_.]*)\b"
        ),
        handle=_handle_automation_git_pull,
        description='"git pull for <project>" — pulls latest changes; refuses if the working tree has uncommitted changes.',
    ),
    Command(
        name="automation_run_tests",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\brun\s+(?:the\s+)?tests?\s+(?:for|on)\s+(?P<project>[a-z0-9][a-z0-9\-_.]*)\b"
        ),
        handle=_handle_automation_run_tests,
        description='"run tests for <project>" — runs that project\'s own declared test command.',
    ),
    Command(
        name="automation_run_build",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\brun\s+(?:the\s+)?build\s+(?:for|on)\s+(?P<project>[a-z0-9][a-z0-9\-_.]*)\b"
        ),
        handle=_handle_automation_run_build,
        description='"run the build for <project>" — runs that project\'s own declared build script.',
    ),
    # ------------- Phase 9/10: CYBER SINGH EPISODES workflow -------------
    # Appended after every Phase 1-8 command so none of their matching
    # behavior/order changes. Trigger words ("prepare", "episode",
    # "youtube upload for", "social posts for") are distinct from every
    # phrase above -- none of Phase 1-8's patterns use "prepare" or
    # "episode" at all.
    Command(
        name="episode_prepare",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bprepare\s+cyber\s+singh\s+episode\s+(?P<episode>\d+)\b"),
        handle=_handle_episode_prepare,
        description='"prepare Cyber Singh episode <N>" — creates/ensures the local episode record exists.',
    ),
    Command(
        name="episode_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:check|show)\s+episode\s+(?P<episode>\d+)(?:\s+status)?\b"
            r"|\bepisode\s+(?P<episode_pb>\d+)\s*(?:baare\s+dass|ch\s+ki\s+hoya)\b"
            r"|\b(?:cyber\s+)?episode\s+(?P<episode_chk>\d+)\s+check\s+karo\b"
            r"|\bepisode\s+(?P<ep_start>\d+)\s*(?:ton|to|-)\s*(?P<ep_end>\d+)\s+summary\b"
        ),
        handle=_handle_episode_status,
        description='"check episode <N>" / "show episode <N> status" / "Episode <N> baare dass" — speaks the episode\'s story/workflow status.',
    ),
    Command(
        name="youtube_check_ready",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bcheck\s+if\s+episode\s+(?P<episode>\d+)\s+is\s+ready\s+to\s+upload\b"),
        handle=_handle_youtube_check_ready,
        description='"check if episode <N> is ready to upload" — speaks whether the episode has everything YouTube needs.',
    ),
    Command(
        name="youtube_prepare_upload",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bprepare\s+youtube\s+upload\s+for\s+episode\s+(?P<episode>\d+)\b"),
        handle=_handle_youtube_prepare_upload,
        description='"prepare YouTube upload for episode <N>" — validates assets and prepares title/description/tags; never uploads.',
    ),
    Command(
        name="social_prepare_posts",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bprepare\s+social\s+posts?\s+for\s+episode\s+(?P<episode>\d+)\b"),
        handle=_handle_social_prepare_posts,
        description='"prepare social posts for episode <N>" — drafts per-platform captions/metadata; never publishes.',
    ),
    # ------------------------- Phase 11: memory -------------------------
    # Appended after every Phase 1-10 command so none of their matching
    # behavior/order changes. "remember"/"forget" aren't used by any
    # phrase above. memory_recall's "about <key>" pattern and
    # memory_list's negative lookahead keep "what do you remember" and
    # "what do you remember about X" from ever matching each other's
    # command.
    Command(
        name="memory_remember",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bremember\s+(?:that\s+)?(?P<key>.+?)\s+is\s+(?P<value>.+)$"),
        handle=_handle_memory_remember,
        description='"remember <fact> is <value>" — stores a fact locally. Refuses anything that looks like a credential.',
    ),
    Command(
        name="memory_recall",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bwhat\s+do\s+you\s+remember\s+about\s+(?P<key>.+)$"),
        handle=_handle_memory_recall,
        description='"what do you remember about <fact>" — speaks back a previously remembered fact.',
    ),
    Command(
        name="memory_forget",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bforget\s+(?:about\s+)?(?P<key>.+)$"),
        handle=_handle_memory_forget,
        description='"forget <fact>" — deletes one remembered fact from local memory.',
    ),
    Command(
        name="memory_list",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bwhat\s+do\s+you\s+remember\b(?!\s+about)"),
        handle=_handle_memory_list,
        description='"what do you remember" — speaks everything currently remembered.',
    ),
    # -------------- Phase 12: confirmation resolution --------------
    # Appended last. Fully anchored (^...$) so only a BARE "yes"/"no"
    # (or a short fixed set of equivalents) matches -- never a
    # substring inside a longer, unrelated sentence. See the module
    # docstring above for why that matters.
    Command(
        name="confirm_yes",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"^(?:yes|confirm|confirmed|do it|go ahead)$"),
        handle=_handle_confirm_yes,
        description='"yes" / "confirm" / "do it" / "go ahead" — confirms whatever action is currently pending confirmation.',
    ),
    Command(
        name="confirm_no",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"^(?:no|cancel|never\s*mind)$"),
        handle=_handle_confirm_no,
        description='"no" / "cancel" / "never mind" — cancels whatever action is currently pending confirmation.',
    ),
    # ------------------- Phase 15: Episode Studio -------------------
    # Appended after every Phase 1-12 command so none of their matching
    # behavior/order changes. "workspace" isn't used by any phrase
    # above -- distinct from Phase 9's "prepare Cyber Singh episode <N>"
    # (which only ensures the database record exists) and reserved
    # separately from a future bare "create Cyber Singh episode <N>"
    # (Phase 25's end-to-end pipeline trigger) since this pattern
    # requires the trailing word "workspace".
    Command(
        name="episode_workspace_create",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:create|set\s*up)\s+episode\s+(?P<episode>\d+)\s+workspace\b"),
        handle=_handle_episode_workspace_create,
        description='"create episode <N> workspace" / "set up episode <N> workspace" — creates the episode\'s local production folders (assets, scenes, images, videos, audio, thumbnail, exports, logs).',
    ),
    # ------------------- Phase 16: AI Story Engine -------------------
    # Appended after every Phase 1-15 command so none of their matching
    # behavior/order changes. "analyze"/"story" aren't used by any
    # phrase above.
    Command(
        name="episode_story_analyze",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\banalyze\s+episode\s+(?P<episode>\d+)\s+story\b"),
        handle=_handle_episode_story_analyze,
        description='"analyze episode <N> story" — runs the AI story engine (characters, locations, scenes, prompts). Reports PROVIDER_NOT_CONFIGURED/NOT_IMPLEMENTED — no fabricated analysis is ever produced.',
    ),
    # ------------------- Phase 25: CYBER SINGH COMMAND CENTER -------------------
    # Appended after every Phase 1-16 command so none of their matching
    # behavior/order changes. Every pattern below requires its own
    # distinct trigger word(s) immediately adjacent to the captured
    # episode/scene number(s) -- by construction none of them can match
    # a substring of any other command above OR of each other (verified
    # explicitly in tests/test_phase25.py's collision tests): e.g.
    # "di image banao" (image generation) requires "banao" DIRECTLY
    # after "image", so it can never match inside "di image ton video
    # banao" (image-to-video), and "episode <N> bana(o)?" (full
    # pipeline) requires "bana"/"banao" DIRECTLY after the digit, so it
    # can never match any of the other "episode <N> <connector> ...
    # banao/karo" phrasings below (all of which have a connector word
    # between the digit and the trigger verb).
    Command(
        name="episode_stage_scenes",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+di\s+scenes?\s+banao\b"),
        handle=_make_stage_handler("scenes"),
        description='"episode <N> di scene(s) banao" — confirms the scene breakdown (a local check of already-produced AI-analysis data; produces nothing new).',
    ),
    Command(
        name="episode_stage_image_prompts",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+di\s+image\s+prompts?\s+banao\b"),
        handle=_make_stage_handler("image_prompts"),
        description='"episode <N> di image prompt(s) banao" — confirms image-generation prompts exist for every scene (a local check; never generates images).',
    ),
    Command(
        name="episode_stage_image_generate",
        # Every "di" is optional (Phase 17 widened this from Phase 25's
        # original "di"-required pattern to also accept "episode <N>
        # Scene <M> image banao" with no "di" anywhere, per explicit
        # spec) -- the required, fixed core is still "episode <N> ...
        # [scene <M> ...] image banao"; collision safety is unaffected
        # since every neighboring command's pattern is disjoint at a
        # DIFFERENT token junction (e.g. "image ton video banao" vs
        # this pattern's "image banao" requires "banao" directly after
        # "image", so it still can't match inside "image ton video
        # banao" regardless of "di" being optional elsewhere).
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s+(?:di\s+)?"
            r"(?:scene\s+(?P<scene>\d+)\s+(?:di\s+)?)?image\s+banao\b"
        ),
        handle=_make_stage_handler("image_generation"),
        description='"episode <N> di image banao" / "episode <N> Scene <M> image banao" / "episode <N> di Scene <M> di image banao" — generates a scene\'s image via the configured provider (Phase 17). Reports PROVIDER_NOT_CONFIGURED/NOT_IMPLEMENTED honestly when none is configured — never fakes an image.',
    ),
    Command(
        name="episode_stage_image_qc",
        # Every "di"/"da" is optional; accepts both Punjabi-first
        # ("episode <N> da image QC karo") and English-first ("check
        # image quality for episode <N>", "image QC for episode <N>
        # scene <M>") phrasings.  A conditional regex (?(pfx)...|...)
        # avoids duplicate named capture groups: if an English prefix
        # (check/verify/qc/image quality check/image qc + for/of/in)
        # was present before "episode", the suffix is optional (just
        # "images?" optionally); otherwise the suffix must contain an
        # explicit QC keyword (image qc/check/quality check + optional
        # karo).  Collision-safe: this pattern never matches "image
        # banao" (image generation) or "image prompt banao" (image
        # prompts) because neither contains a QC keyword in the
        # required position.
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"(?:(?P<pfx_img>"
            r"(?:check|verify)\s+(?:the\s+)?image\s+quality\s+(?:for|of|in)"
            r"|(?:image\s+quality\s+check|image\s+qc)\s+(?:for|of|in)"
            r"|(?:qc|verify)\s+(?:the\s+)?images?\s+(?:for|of|in)?"
            r")|(?P<pfx_bare>"
            r"qc|verify"
            r"))?\s*"
            r"\bepisode\s+(?P<episode>\d+)\s*"
            r"(?:(?:di|da)\s+)?"
            r"(?:scene\s+(?P<scene>\d+)\s*(?:di|da)?\s*)?"
            r"(?(pfx_img)"
            r"(?:\s*images?)?"
            r"|"
            r"(?(pfx_bare)"
            r"(?:\s*images?)"
            r"|"
            r"(?:image\s+quality|images?)\s+(?:qc|quality\s+check|check)(?:\s+karo)?"
            r"))\b"
        ),
        handle=_make_stage_handler("image_qc"),
        description=(
            '"episode <N> da image QC karo" / "episode <N> di Scene <M> da image check karo" / '
            '"check image quality for episode <N>" / "image QC for episode <N> scene <M>" / '
            '"verify episode <N> images" — runs deterministic image quality checks on the '
            "scene's generated image (Phase 18). Reports honestly: file exists, valid format, "
            "dimensions, path confinement, format integrity, not a placeholder. Visual/AI "
            "checks are NOT_IMPLEMENTED in this build."
        ),
    ),
    Command(
        name="episode_stage_video_generate",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s*(?:(?:di|da)\s+)?"
            r"(?:scene\s+(?P<scene>\d+)\s*(?:(?:di|da)\s+)?)?"
            r"(?:video|video\s+clip)\s+banao\b"
        ),
        handle=_make_stage_handler("video_generation"),
        description=(
            '"episode <N> di video banao" / "episode <N> scene <M> video banao" / '
            '"episode <N> di scene <M> di video banao" — video generation (Phase 19). '
            "Never fakes a video. Requires QC-passed source images."
        ),
    ),
    Command(
        name="episode_stage_video_qc",
        # Every "di"/"da" is optional; accepts both Punjabi-first
        # ("episode <N> da video QC karo", "Cyber, Episode 11 di Scene 1 di video QC karo",
        # "Episode 11 Scene 1 video check karo") and English-first ("check
        # video quality for episode <N>", "verify Episode 11 video", "video QC for
        # episode <N> scene <M>") phrasings. A conditional regex avoids
        # duplicate named capture groups: if a video-specific English prefix
        # (check/verify/qc/video quality check/video qc + for/of/in)
        # was present before "episode", the suffix is optional (just
        # "video(s)" optionally); if a bare prefix (qc/verify) was present,
        # the suffix MUST specify video(s); otherwise the suffix must contain an
        # explicit QC keyword (video qc/check/quality check + optional karo).
        # Collision-safe: never matches "video banao" (generation) because
        # neither contains a QC keyword in the required position.
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"(?:(?P<pfx_vid>"
            r"(?:check|verify)\s+(?:the\s+)?video\s+quality\s+(?:for|of|in)"
            r"|(?:video\s+quality\s+check|video\s+qc)\s+(?:for|of|in)"
            r"|(?:qc|verify)\s+(?:the\s+)?(?:videos?|video\s+clips?)\s+(?:for|of|in)?"
            r")|(?P<pfx_bare_v>"
            r"qc|verify"
            r"))?\s*"
            r"\bepisode\s+(?P<episode>\d+)\s*"
            r"(?:(?:di|da)\s+)?"
            r"(?:scene\s+(?P<scene>\d+)\s*(?:(?:di|da)\s+)?)?"
            r"(?(pfx_vid)"
            r"(?:\s*(?:videos?|video\s+clips?))?"
            r"|"
            r"(?(pfx_bare_v)"
            r"(?:\s*(?:videos?|video\s+clips?))"
            r"|"
            r"(?:video\s+quality|videos?|video\s+clips?)\s+(?:qc|quality\s+check|check|verify)(?:\s+karo)?"
            r"))\b"
            r"|^(?:cyber\s*,?\s*)?(?:is|this)\s+video\s+(?:di|da)?\s*(?:qc|quality\s+check|verify|check)(?:\s+karo)?\b"
            r"|\b(?:is|this)\s+video\s+(?:di|da)?\s*(?:qc|quality\s+check|verify|check)(?:\s+karo)?\b"
        ),
        handle=_make_stage_handler("video_qc"),
        description=(
            '"episode <N> da video QC karo" / "Episode 11 di Scene 1 di video QC karo" / '
            '"Episode 11 Scene 1 video check karo" / "Verify Episode 11 video" — '
            "runs deterministic quality checks on the scene's generated video (Phase 20). "
            "Reports honestly: file exists, valid container, video stream present, resolution, "
            "duration, framerate, path confinement, source image relationship, and script duration. "
            "Visual/AI animation checks are NOT_IMPLEMENTED in this build."
        ),
    ),
    Command(
        name="episode_stage_davinci",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"(?:(?P<pfx_dvc>"
            r"(?:prepare|create|build|make)\s+(?:the\s+)?(?:davinci\s+)?timeline\s+(?:for|of|in)\s+"
            r"|(?:edit|add)\s+"
            r"|(?:check|get|tell\s+me\s+(?:the\s+)?)?davinci\s+status\s+(?:for|of|in)\s+"
            r"))?"
            r"\bepisode\s+(?P<episode>\d+)\s*"
            r"(?:(?:di|da|de|nu)\s+)?"
            r"(?:scene\s+(?P<scene>\d+)\s*(?:(?:di|da|de|nu)\s+)?)?"
            r"(?(pfx_dvc)"
            r"(?:(?:\s+in|\s+to)?\s+davinci(?:\s+timeline)?)?"
            r"|"
            r"(?:"
            r"(?:nu\s+)?davinci\s+ch\s+edit\s+karo"
            r"|(?:di\s+|da\s+)?davinci\s+timeline\s+banao"
            r"|(?:di\s+)?timeline\s+(?:prepare|banao)(?:\s+karo)?"
            r"|(?:de\s+)?(?:qc[- ]passed\s+)?videos?\s+davinci\s+ch\s+add\s+karo"
            r"|(?:nu\s+)?davinci\s+ch\s+add\s+karo"
            r"|(?:da\s+)?davinci\s+status(?:\s+dass|\s+ki\s+aa)?"
            r")"
            r")\b"
            r"|^(?:cyber\s*,?\s*)?(?:eh|is\s+nu|this)\s+(?:nu\s+)?davinci\s+ch\s+(?:add|edit)\s+karo\b"
            r"|\b(?:eh|is\s+nu|this)\s+(?:nu\s+)?davinci\s+ch\s+(?:add|edit)\s+karo\b"
            r"|\badd\s+this\s+to\s+davinci\b"
            r"|\bedit\s+this\s+in\s+davinci\b"
            r"|^(?:cyber\s*,?\s*)?davinci\s+da\s+status(?:\s+dass|\s+ki\s+aa)?\b"
            r"|\bdavinci\s+da\s+status(?:\s+dass|\s+ki\s+aa)?\b"
            r"|^(?:cyber\s*,?\s*)?davinci\s+status\b"
            r"|\bdavinci\s+status\b",
            re.IGNORECASE,
        ),
        handle=_make_stage_handler("davinci"),
        description=(
            '"episode <N> nu DaVinci ch edit karo" / "Episode 9 DaVinci timeline banao" / '
            '"Episode 9 di timeline prepare karo" / "Episode 9 de QC-passed videos DaVinci ch add karo" / '
            '"Cyber, DaVinci da status dass" / "Eh DaVinci ch add karo" — '
            "safe, non-destructive DaVinci Resolve timeline integration and status (Phase 21)."
        ),
    ),
    Command(
        name="episode_stage_sound_color",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+da\s+sound\s+(?:te|and)\s+color\s+karo\b"),
        handle=_make_stage_handler("sound_color"),
        description='"episode <N> da sound te color karo" — sound/color pass. Not implemented yet (Phase 21).',
    ),
    Command(
        # Phase 22 widened this from Phase 25's original "da thumbnail
        # banao"-only pattern to also accept "thumbnail prepare karo"
        # with no connector word -- the required, fixed core is still
        # "episode <N> ... thumbnail ... banao/prepare karo".
        name="episode_stage_thumbnail",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+(?:d[aie]\s+)?thumbnail\s+(?:banao|prepare\s+karo)\b"),
        handle=_make_stage_handler("thumbnail"),
        description='"episode <N> da thumbnail banao" / "episode <N> thumbnail prepare karo" — generates the episode\'s thumbnail via the configured image provider (Phase 22), reusing Phase 17\'s provider boundary. Reports PROVIDER_NOT_CONFIGURED/NOT_IMPLEMENTED honestly when none is configured; never overwrites an existing approved thumbnail.',
    ),
    Command(
        # Phase 22 widened this from Phase 25's original single fixed
        # "title caption te hashtags"-only phrasing to a closed,
        # explicit vocabulary of metadata field names (title/
        # description/caption/hashtags/metadata), joined by "te"/"and",
        # so it also matches "da title banao", "di caption banao", "de
        # hashtags banao", "da title te caption banao", "di YouTube
        # description te hashtags banao", and "da complete metadata
        # banao/prepare karo" -- still never a broad/open-ended regex,
        # every accepted word is one of these five fixed names.
        name="episode_stage_metadata",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s+d[aie]\s+"
            r"(?P<fields>(?:youtube\s+)?(?:complete\s+metadata|metadata|title|description|caption|hashtags?)"
            r"(?:\s+(?:(?:te|and)\s+)?(?:youtube\s+)?(?:complete\s+metadata|metadata|title|description|caption|hashtags?))*)"
            r"\s+(?:banao|prepare\s+karo)\b"
        ),
        handle=_handle_episode_stage_metadata,
        description='"episode <N> da title banao" / "di caption banao" / "de hashtags banao" / "da title te caption banao" / "di YouTube description te hashtags banao" / "da complete metadata banao" — generates exactly the named field(s), deterministically, from the episode\'s real story data. No AI provider needed; refuses honestly if no story information exists yet. Never overwrites an already-set field.',
    ),
    Command(
        name="episode_stage_export",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+final\s+mp4\s+export\s+karo\b"),
        handle=_make_stage_handler("export"),
        description='"episode <N> final MP4 export karo" — final export. Not implemented yet (Phase 21/25).',
    ),
    Command(
        name="episode_pipeline_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+da\s+status\s+(?:ki\s+aa|dass)\b"),
        handle=_handle_command_center_status,
        description='"episode <N> da status ki aa" / "episode <N> da status dass" — speaks a stage-by-stage production status: completed stages, next stage, why it\'s blocked, whether approval is required. Read-only.',
    ),
    Command(
        name="episode_publish_request",
        permission=PermissionLevel.CONFIRM_REQUIRED,
        pattern=re.compile(r"\bepisode\s+(?P<episode>\d+)\s+nu\s+publish\s+karo\b"),
        handle=_handle_command_center_publish,
        description="publish this episode to YouTube",
    ),
    Command(
        name="episode_scene_image_to_video",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s*(?:(?:di|da)\s+)?"
            r"scene\s+(?P<scene>\d+)\s*(?:(?:di|da)\s+)?"
            r"(?:image\s+)?ton\s+video\s+banao\b"
        ),
        handle=_handle_command_center_image_to_video_qualified,
        description=(
            '"episode <N> di scene <M> ton video banao" / "episode <N> scene <M> di image ton video banao" — '
            "video generation from a specific scene's verified image (Phase 19)."
        ),
    ),
    Command(
        name="episode_image_to_video_ambiguous",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:is|this)\s+image\s+ton\s+video\s+banao\b"
            r"|\bmake\s+(?:a\s+)?video\s+from\s+this\s+image\b"
            r"|\bturn\s+this\s+image\s+into\s+a\s+video\b"
            r"|^(?:cyber\s+)?hun\s+is\s+ton\s+video\s+banao\b"
            r"|\bhun\s+is\s+ton\s+video\s+banao\b"
        ),
        handle=_handle_command_center_image_to_video_ambiguous,
        description='"is image ton video banao" / "hun is ton video banao" — uses active session scene or asks which episode/scene.',
    ),
    Command(
        name="episode_run_pipeline",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"\b(?:cyber\s+singh\s+)?episode\s+(?P<episode>\d+)\s+bana(?:o)?\b"),
        handle=_handle_command_center_run_pipeline,
        description='"Cyber Singh episode <N> bana" / "episode <N> banao" — runs every currently-available production stage in order, resuming from wherever the episode already is, stopping honestly at the first unimplemented/blocked/confirmation-required stage.',
    ),
    # ------------------- Phase 23: Publishing Center -------------------
    # Appended after every Phase 1-22/25 command so none of their
    # matching behavior/order changes. "nu <platform> publish karo"
    # requires a platform token directly between "nu" and "publish", so
    # it can never match Phase 25's bare "nu publish karo"
    # (episode_publish_request) and vice versa -- structurally disjoint,
    # order-independent. "approve" is a new trigger word used nowhere
    # else in this registry.
    Command(
        name="episode_publish_platform_request",
        permission=PermissionLevel.CONFIRM_REQUIRED,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s+nu\s+(?P<platform>youtube|instagram|facebook|linkedin|twitter|x)\s+publish\s+karo\b"
        ),
        handle=_handle_episode_publish_platform_request,
        description="publish this episode to the named platform",
    ),
    Command(
        # Phase 23 CRITICAL SECURITY AMENDMENT: this command is SAFE,
        # not CONFIRM_REQUIRED -- it can never itself publish, approve,
        # or change EpisodeState. It only validates that a REAL,
        # still-pending confirmation exists for this exact episode +
        # platform + publish action (app/publishing/approval.py) before
        # forwarding to the EXISTING, unmodified confirmation-resolution
        # path -- exactly the same security shape as confirm_yes/
        # confirm_no (also SAFE, also only ever resolves an
        # already-CONFIRM_REQUIRED-gated pending action). Never treats
        # the phrase alone as proof of a prior request.
        #
        # Phase 24 widens this pattern (in place, same command name --
        # not a new command) with two ADDITIVE alternatives, using
        # distinct group names ("episode2") to avoid Python re's
        # duplicate-named-group restriction across | branches:
        #   - "approve episode <N> publish" (platform omitted) -- the
        #     optional platform group already made this possible; the
        #     original exact phrase "approve episode <N> <platform>
        #     publish" still matches identically via the same branch.
        #   - "episode <N> nu approve karo" (Punjabi, no platform word
        #     at all).
        # Both bare forms resolve to platform=None, which
        # pending_matches_publish_request() (app/publishing/approval.py)
        # only ever treats as "whatever is actually pending for this
        # exact episode" -- safe because ConfirmationStore holds at most
        # one pending confirmation at a time, never a relaxation of the
        # exact-match rule.
        name="episode_approve_platform_publish",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bapprove\s+episode\s+(?P<episode>\d+)\s+(?:(?P<platform>youtube|instagram|facebook|linkedin|twitter|x)\s+)?publish\b"
            r"|\bepisode\s+(?P<episode2>\d+)\s+nu\s+approve\s+karo\b"
        ),
        handle=_handle_episode_approve_platform_publish,
        description='"Approve Episode <N> <platform> publish" (or bare "Approve Episode <N> publish" / "Episode <N> nu approve karo") — approves ONLY a real, exact-matching pending publish confirmation for that episode; refuses safely if none exists.',
    ),
    # ------------------- Phase 24: Approval + Safety System -------------------
    # Appended after every Phase 1-23/25/26 command so none of their
    # matching behavior/order changes. "cancel"/"approval"/"visibility"
    # are new trigger words used nowhere else in this registry.
    Command(
        # SAFE, same security shape as episode_approve_platform_publish
        # above -- never publishes, never approves, never changes
        # EpisodeState on its own. Only resolves a REAL, exact-matching
        # pending confirmation with confirmed=False (app/publishing/
        # approval.py's pending_matches_publish_request(), reused
        # unchanged). Two group-name-disjoint alternatives for the two
        # required phrasings, same technique as the approve command
        # above.
        name="episode_cancel_platform_publish",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bcancel\s+episode\s+(?P<episode>\d+)\s+(?P<platform>youtube|instagram|facebook|linkedin|twitter|x)\s+publish\b"
            r"|\bepisode\s+(?P<episode2>\d+)\s+(?P<platform2>youtube|instagram|facebook|linkedin|twitter|x)\s+publish\s+cancel\s+karo\b"
        ),
        handle=_handle_episode_cancel_platform_publish,
        description='"Cancel Episode <N> <platform> publish" — cancels ONLY a real, exact-matching pending publish confirmation for that episode and platform; refuses safely if none exists; never publishes, never approves.',
    ),
    Command(
        # SAFE, read-only: never approves, cancels, or otherwise touches
        # the confirmation store. Platform is optional -- bare form
        # shows a per-platform overview, platform-qualified form shows
        # one platform's full readiness/approval detail.
        name="episode_approval_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s+(?:(?P<platform>youtube|instagram|facebook|linkedin|twitter|x)\s+)?(?:publish\s+)?approval\s+(?:status(?:\s+ki\s+aa)?|dikhao)\b"
        ),
        handle=_handle_episode_approval_status,
        description="read-only approval/publish-readiness preview for this episode (all platforms, or one named platform) — never itself approves anything",
    ),
    Command(
        # LOW_RISK: a single local field write on the episode record
        # (app/core/episodes.py::Episode.visibility, default "private").
        # Never publishes anything and never silently switches to
        # "public" -- only this explicit command changes it.
        name="episode_set_visibility",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bepisode\s+(?P<episode>\d+)\s+di\s+visibility\s+(?P<visibility>private|unlisted|public)\s+karo\b"
        ),
        handle=_handle_episode_set_visibility,
        description="set this episode's publish visibility to private, unlisted, or public (does not publish anything)",
    ),
    # ------------------- Real-world JARVIS control layer -------------------
    # Appended after every Phase 1-26 command so none of their matching
    # behavior/order changes. "davinci kholo"/"cyber singh folder
    # kholo"/"is X running" are new trigger shapes that don't overlap
    # any earlier command's own trigger words (verified: the existing
    # episode_stage_davinci command only matches "davinci status"/
    # "davinci ch edit karo"/"davinci timeline banao" -- never "kholo").
    Command(
        # SAFE, same class as open_chrome/open_vscode -- a fixed,
        # allowlisted local application launch, never a shell command.
        name="open_davinci",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?davinci(?:\s+resolve)?\b"
            r"|\bdavinci(?:\s+resolve)?" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_davinci,
        description='"open/launch/start DaVinci Resolve", or "DaVinci kholo" — launches DaVinci Resolve from its allowlisted install path; verifies the real process actually started before claiming success, and never re-launches if it\'s already running.',
    ),
    Command(
        # LOW_RISK, same class as open_downloads -- opens one fixed,
        # already-known real folder in Explorer (app.image.references.
        # reference_root(), reused unchanged, not a new path).
        name="open_cyber_singh_folder",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:my\s+|the\s+)?cyber\s+singh\s+(?:source\s+)?folder\b"
            r"|\b(?:meri\s+)?cyber\s+singh\s+(?:source\s+)?folder" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_cyber_singh_folder,
        description='"open Cyber Singh folder", or "meri Cyber Singh folder kholo" — opens this project\'s real, known Cyber Singh source-asset root folder in Explorer.',
    ),
    Command(
        # SAFE, read-only: reports real OS process presence for a small,
        # closed set of allowlisted apps -- never launches or closes
        # anything itself.
        name="app_running_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bis\s+(?P<app>chrome|google\s+chrome|davinci(?:\s+resolve)?|vscode|vs\s*code|visual\s+studio\s+code)\s+running\b"
            r"|\b(?P<app2>chrome|davinci(?:\s+resolve)?|vscode|vs\s*code|visual\s+studio\s+code)\s+chal(?:da)?\s+(?:reha|riha)\s+hai\b"
        ),
        handle=_handle_app_running_status,
        description='"is Chrome running" / "DaVinci chal reha hai" — reports whether a real OS process for that allowlisted app is currently running. Read-only.',
    ),
    # ------------------- Hardware controls (JARVIS Stage 1) -------------------
    Command(
        name="volume_set",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:set\s+)?volume\s+(?:to\s+)?(?P<percent>\d{1,3})(?:\s*%)?\b"
            r"|\bvolume\s+(?:nu\s+)?(?P<percent2>\d{1,3})(?:\s*%)?\s*(?:te\s+)?karo\b"
            r"|\bawaz\s+(?P<percent3>\d{1,3})(?:\s*%)?\s*karo\b"
        ),
        handle=_handle_volume_set,
        description='"volume 50" / "set volume to 50 percent" / "volume 50 karo" — sets master volume percentage.',
    ),
    Command(
        name="volume_up",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:increase|raise|turn\s+up)\s+(?:the\s+)?(?:volume|sound)\b"
            r"|\bvolume\s+up(?:\s+karo)?\b"
            r"|\b(?:volume|awaz)\s+(?:vadhao|vadha|vadh\s+karo|uchi\s+karo)\b"
        ),
        handle=_handle_volume_up,
        description='"volume up" / "increase volume" / "volume vadhao" — increases master volume by 10%.',
    ),
    Command(
        name="volume_down",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:decrease|lower|turn\s+down)\s+(?:the\s+)?(?:volume|sound)\b"
            r"|\bvolume\s+down(?:\s+karo)?\b"
            r"|\b(?:volume|awaz)\s+(?:ghatao|ghata|ghatt\s+karo|kam\s+karo)\b"
        ),
        handle=_handle_volume_down,
        description='"volume down" / "decrease volume" / "volume ghatao" — decreases master volume by 10%.',
    ),
    Command(
        name="volume_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:what\s+is\s+the|current|check)\s+volume\b"
            r"|\bvolume\s+(?:kini|kinni|kitni)\s+(?:hai|aa)\b"
        ),
        handle=_handle_volume_status,
        description='"check volume" / "volume kini aa" — reports current master volume percentage.',
    ),
    Command(
        name="unmute_audio",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\bunmute(?:\s+(?:the\s+)?(?:audio|sound|volume))?\b"
            r"|\b(?:audio|volume|awaz)\s+(?:unmute\s+karo|kholo|chalu\s+karo)\b"
        ),
        handle=_handle_unmute_audio,
        description='"unmute" / "unmute audio" / "awaz kholo" — restores audio playback volume.',
    ),
    Command(
        name="mute_audio",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:mute|silence)(?:\s+(?:the\s+)?(?:audio|sound|volume))?\b"
            r"|\b(?:audio|volume|awaz)\s+(?:mute\s+karo|band\s+karo)\b"
        ),
        handle=_handle_mute_audio,
        description='"mute" / "mute audio" / "awaz band karo" — mutes master audio output.',
    ),
    Command(
        name="brightness_set",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:set\s+)?brightness\s+(?:to\s+)?(?P<percent>\d{1,3})(?:\s*%)?\b"
            r"|\bbrightness\s+(?:nu\s+)?(?P<percent2>\d{1,3})(?:\s*%)?\s*(?:te\s+)?karo\b"
        ),
        handle=_handle_brightness_set,
        description='"brightness 70" / "set brightness to 70 percent" / "brightness 70 karo" — sets screen brightness.',
    ),
    Command(
        name="brightness_up",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:increase|raise|turn\s+up)\s+(?:the\s+)?brightness\b"
            r"|\bbrightness\s+up(?:\s+karo)?\b"
            r"|\bbrightness\s+(?:vadhao|vadh\s+karo)\b"
        ),
        handle=_handle_brightness_up,
        description='"brightness up" / "increase brightness" / "brightness vadhao" — increases brightness by 10%.',
    ),
    Command(
        name="brightness_down",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:decrease|lower|turn\s+down|dim)\s+(?:the\s+)?brightness\b"
            r"|\bbrightness\s+down(?:\s+karo)?\b"
            r"|\bbrightness\s+(?:ghatao|ghatt\s+karo|kam\s+karo)\b"
            r"|\bdim\s+(?:the\s+)?screen\b"
        ),
        handle=_handle_brightness_down,
        description='"brightness down" / "dim screen" / "brightness ghatao" — decreases brightness by 10%.',
    ),
    Command(
        name="brightness_status",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:what\s+is\s+the|current|check)\s+brightness\b"
            r"|\bbrightness\s+(?:kini|kinni|kitni)\s+(?:hai|aa)\b"
        ),
        handle=_handle_brightness_status,
        description='"check brightness" / "brightness kini aa" — reports current screen brightness percentage.',
    ),
    # ------------------- Phase 4: JARVIS computer control commands -------------------
    Command(
        name="focus_application",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:switch\s+to|focus(?:\s+on)?|bring\s+forward|bring\s+up|show)\s+(?:the\s+)?(?P<app>" + _ALLOWLISTED_APP_NAMES + r")(?:\s+(?:app|window|forward))?\b"
            r"|\b(?P<app2>" + _ALLOWLISTED_APP_NAMES + r")\s+(?:te\s+switch\s+karo|samne\s+le\s+aao|dikhayo)\b"
        ),
        handle=_handle_focus_application,
        description='"switch to Chrome" / "focus VS Code" / "bring Spotify forward" — brings application to front.',
    ),
    Command(
        name="close_application",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:close|quit|exit|shut\s+down)\s+(?:the\s+)?(?P<app>" + _ALLOWLISTED_APP_NAMES + r")(?:\s+app)?\b"
            r"|\b(?P<app2>" + _ALLOWLISTED_APP_NAMES + r")\s+(?:band\s+karo|close\s+karo)\b"
        ),
        handle=_handle_close_application,
        description='"close Chrome" / "Notepad band karo" — closes allowlisted app after confirmation.',
    ),
    Command(
        name="open_spotify",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?spotify\b"
            r"|\bspotify" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_spotify,
        description='"open Spotify" / "Spotify kholo" — launches Spotify.',
    ),
    Command(
        name="open_chatgpt",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?chatgpt\b"
            r"|\bchatgpt" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_chatgpt,
        description='"open ChatGPT" / "ChatGPT kholo" — opens chatgpt.com in browser.',
    ),
    Command(
        name="open_fiverr",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?fiverr\b"
            r"|\bfiverr" + _HINGLISH_OPEN_SUFFIX
        ),
        handle=_handle_open_fiverr,
        description='"open Fiverr" / "Fiverr kholo" — opens fiverr.com in browser.',
    ),
    Command(
        name="open_project_folder",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(
            r"\b(?:open|launch|show)\s+(?:up\s+)?(?:the\s+)?(?:cyber\s+)?project(?:\s+folder)?\b"
            r"|\b(?:cyber\s+)?project\s+folder\s+kholo\b"
        ),
        handle=_handle_open_project_folder,
        description='"open project folder" / "open Cyber project" — opens project root folder.',
    ),
    Command(
        name="open_approved_file",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\bopen\s+file\s+(?P<filename>[a-z0-9_\-\.]+)\s+in\s+(?P<location>[a-z0-9_\-]+)\b"
            r"|\bopen\s+(?P<filename2>[a-z0-9_\-\.]+)\s+from\s+(?P<location2>[a-z0-9_\-]+)\b"
        ),
        handle=_handle_open_approved_file,
        description='"open file notes.txt in documents" — opens approved file in approved folder.',
    ),
    # --- Cyber Phase 5: Smart Browser ---
    Command(
        name="browser_back",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:go\s+back|browser\s+back|previous\s+page)\b"),
        handle=_handle_browser_back,
        description='"go back" / "browser back" / "previous page" — navigates back in browser history.',
    ),
    Command(
        name="browser_forward",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:go\s+forward|browser\s+forward|next\s+page)\b"),
        handle=_handle_browser_forward,
        description='"go forward" / "browser forward" / "next page" — navigates forward in browser history.',
    ),
    Command(
        name="browser_new_tab",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:open\s+(?:a\s+)?new\s+tab|new\s+tab)\b"),
        handle=_handle_browser_new_tab,
        description='"new tab" / "open a new tab" — opens a new browser tab.',
    ),
    Command(
        name="browser_switch_tab",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:switch\s+(?:to\s+)?tab|go\s+to\s+tab)\s+(?P<tab_num>\d+)\b"),
        handle=_handle_browser_switch_tab,
        description='"switch to tab 2" / "go to tab 1" — switches to the specified browser tab.',
    ),
    Command(
        name="browser_close_tab",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:close\s+tab|close\s+this\s+tab)\b"),
        handle=_handle_browser_close_tab,
        description='"close tab" / "close this tab" — closes current browser tab.',
    ),
    Command(
        name="browser_list_tabs",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:list\s+tabs|show\s+tabs|what\s+tabs\s+are\s+open)\b"),
        handle=_handle_browser_list_tabs,
        description='"list tabs" / "show tabs" / "what tabs are open" — lists open browser tabs.',
    ),
    Command(
        name="browser_safe_click",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:click|press)\s+(?:on\s+)?(?:the\s+)?(?P<target>.+?)(?:\s+(?:button|link))?$"
            r"|^(?P<target2>.+?)(?:\s+button)?\s+(?:te\s+)?click\s+karo$"
        ),
        handle=_handle_browser_safe_click,
        description='"click search button" / "click on submit" — safely clicks an element on page.',
    ),
    Command(
        name="browser_safe_fill",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(
            r"\b(?:type|enter|fill)\s+(?P<value>.+?)\s+(?:in|into)\s+(?:the\s+)?(?P<target>.+?)(?:\s+(?:field|box|input))?$"
        ),
        handle=_handle_browser_safe_fill,
        description='"type hello in search input" — safely fills text into an input field.',
    ),
    # --- Cyber Phase 6: Universal Knowledge + Web Intelligence ---
    Command(
        name="web_research",
        permission=PermissionLevel.SAFE,
        pattern=re.compile(r"\b(?:research|web\s+research|deep\s+research)\s+(?P<topic>.+)$"),
        handle=_handle_web_research,
        description='"research quantum computing" — performs web research.',
    ),
]
