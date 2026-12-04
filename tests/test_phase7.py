"""
Phase 7 tests: file management (app/files/tools.py), the new file_*
CommandContext fields/commands in app/ai/commands.py, and security
regression tests proving voice input can never touch a file/folder
outside a small allowlist of approved folders, and that no delete
operation exists anywhere in the registry.

Uses the exact same fake/injection pattern as tests/test_phase5.py and
tests/test_phase6.py for command-registry tests. app/files/tools.py's
real filesystem functions are exercised against pytest's `tmp_path`
fixture (real files, no mocking needed -- these operations are
genuinely safe to run for real) with app.files.tools._approved_folders
monkeypatched to point at tmp_path instead of the real Desktop/
Documents/Downloads, so nothing on the machine running these tests is
ever touched.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext, normalize  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.core.config import Settings, settings  # noqa: E402
import app.files.tools as tools_mod  # noqa: E402
from app.files.tools import (  # noqa: E402
    FileOpsError,
    create_file,
    create_folder,
    list_folder,
    move_file,
    read_file,
    resolve_safe_path,
)
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


# --------------------------- fakes (mirrors test_phase4/5/6.py) ---------------------------

class FakeContext:
    """Extends the established Phase 4/5/6 fake pattern with the new
    Phase 7 file_* callables -- no real filesystem access."""

    def __init__(self):
        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self.created_folders = []
        self.created_files = []
        self.listed = []
        self.read_calls = []
        self.moved = []
        self._list_result = ["a.txt", "b.txt"]
        self._read_result = "file body text"

    # Phase 4/5 (unused by these tests but required by CommandContext's
    # shape when run through find_command/execute_command end-to-end).
    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return "/fake/Downloads"

    def get_system_status(self):
        return {"cpu_percent": 1.0, "ram_percent": 1.0, "disk_percent": 1.0}

    def now(self):
        import datetime as _dt
        return _dt.datetime(2026, 1, 1, 9, 30)

    # Phase 6 (unused here but required by CommandContext's shape).
    def browser_open(self):
        pass

    def browser_close(self):
        pass

    def browser_navigate(self, target):
        return f"https://{target}"

    def browser_search(self, query):
        return f"https://search/{query}"

    def browser_read_page(self):
        return ""

    def browser_scroll(self, direction):
        pass

    def browser_get_info(self):
        return {}

    # Phase 7
    def file_create_folder(self, location, name):
        self.created_folders.append((location, name))
        return f"/{location}/{name}"

    def file_create(self, location, name):
        self.created_files.append((location, name))
        return f"/{location}/{name}"

    def file_list(self, location):
        self.listed.append(location)
        return self._list_result

    def file_read(self, location, name):
        self.read_calls.append((location, name))
        return self._read_result

    def file_move(self, name, source, dest):
        self.moved.append((name, source, dest))
        return f"/{dest}/{name}"


def _run(transcript: str, ctx: FakeContext | None = None):
    ctx = ctx or FakeContext()
    result = execute_command(transcript, context=ctx)
    return result, ctx


# =====================================================================
# CommandContext shape
# =====================================================================

def test_command_context_gained_exactly_the_phase7_file_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    phase7_fields = {
        "file_create_folder", "file_create", "file_list", "file_read", "file_move",
    }
    assert phase7_fields <= field_names


def test_command_context_has_no_delete_field():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    assert not any("delete" in name for name in field_names)


# =====================================================================
# app/files/tools.py -- allowlist / safe-path resolution (pure, no I/O)
# =====================================================================

@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Points app.files.tools's approved-folder set at a tmp_path
    sandbox instead of the real Desktop/Documents/Downloads, so tests
    never touch anything on the machine actually running them."""
    documents = tmp_path / "documents"
    downloads = tmp_path / "downloads"
    documents.mkdir()
    downloads.mkdir()
    folders = {"documents": documents, "downloads": downloads}
    monkeypatch.setattr(tools_mod, "_approved_folders", lambda: dict(folders))
    return {"root": tmp_path, "documents": documents, "downloads": downloads}


def test_resolve_safe_path_accepts_a_plain_name_in_an_approved_folder(sandbox):
    path = resolve_safe_path("documents", "notes.txt")
    assert path == sandbox["documents"] / "notes.txt"


def test_resolve_safe_path_is_case_and_whitespace_insensitive_on_location(sandbox):
    path = resolve_safe_path("  Documents  ", "notes.txt")
    assert path == sandbox["documents"] / "notes.txt"


def test_resolve_safe_path_rejects_an_unapproved_location(sandbox):
    with pytest.raises(FileOpsError, match="not an approved folder"):
        resolve_safe_path("system32", "notes.txt")


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "../evil.txt",
        "..\\evil.txt",
        "..",
        ".",
        "sub/evil.txt",
        "sub\\evil.txt",
        "C:\\Windows\\evil.txt",
        "",
        "   ",
        "a\x00b.txt",
    ],
)
def test_resolve_safe_path_rejects_traversal_and_unsafe_names(sandbox, unsafe_name):
    with pytest.raises(FileOpsError):
        resolve_safe_path("documents", unsafe_name)


def test_resolve_safe_path_extra_folder_from_settings_is_reachable_by_its_own_name(
    tmp_path, monkeypatch
):
    extra = tmp_path / "Projects"
    extra.mkdir()
    fake_settings = dataclasses.replace(settings, file_approved_folders=str(extra))
    monkeypatch.setattr(tools_mod, "settings", fake_settings)
    path = resolve_safe_path("projects", "readme.txt")
    assert path == extra / "readme.txt"


def test_fixed_folder_name_wins_over_a_same_named_extra_folder(tmp_path, monkeypatch):
    # A configured extra folder whose basename happens to be "documents"
    # must never shadow the real, fixed Documents folder.
    extra_named_documents = tmp_path / "documents"
    extra_named_documents.mkdir()
    fake_settings = dataclasses.replace(
        settings, file_approved_folders=str(extra_named_documents)
    )
    monkeypatch.setattr(tools_mod, "settings", fake_settings)
    folders = tools_mod._approved_folders()
    assert folders["documents"] != extra_named_documents
    assert folders["documents"] == tools_mod._fixed_approved_folders()["documents"]


def test_fixed_approved_folders_handles_reference_root_exception(monkeypatch):
    """
    If reference_root() throws an exception (e.g. unavailable module/path),
    _fixed_approved_folders should catch it, ignore it, and still return
    the baseline dict without crashing.
    """
    def raising_reference_root():
        raise Exception("Simulated error in reference_root")

    # Mock `reference_root` directly in `app.image.references` since it is
    # imported locally in `_fixed_approved_folders`
    import app.image.references
    monkeypatch.setattr(
        app.image.references, "reference_root", raising_reference_root
    )

    folders = tools_mod._fixed_approved_folders()

    assert "desktop" in folders
    assert "documents" in folders
    assert "downloads" in folders
    assert "cyber_singh" not in folders


def test_settings_parses_file_approved_folders_env_var(monkeypatch):
    monkeypatch.setenv("FILE_APPROVED_FOLDERS", r"C:\Users\hp\Projects, D:\Notes")
    s = Settings()
    assert s.file_approved_folders == r"C:\Users\hp\Projects, D:\Notes"
    monkeypatch.delenv("FILE_APPROVED_FOLDERS", raising=False)


def test_settings_file_approved_folders_defaults_to_empty(monkeypatch):
    monkeypatch.delenv("FILE_APPROVED_FOLDERS", raising=False)
    assert Settings().file_approved_folders == ""


# =====================================================================
# app/files/tools.py -- real filesystem operations (tmp_path sandbox)
# =====================================================================

def test_create_folder_creates_an_empty_folder(sandbox):
    result = create_folder("documents", "Notes")
    created = sandbox["documents"] / "Notes"
    assert created.is_dir()
    assert result == str(created)


def test_create_folder_refuses_to_overwrite_an_existing_entry(sandbox):
    (sandbox["documents"] / "Notes").mkdir()
    with pytest.raises(FileOpsError, match="already exists"):
        create_folder("documents", "Notes")


def test_create_file_writes_the_given_content(sandbox):
    result = create_file("downloads", "todo.txt", content="buy milk")
    created = sandbox["downloads"] / "todo.txt"
    assert created.read_text(encoding="utf-8") == "buy milk"
    assert result == str(created)


def test_create_file_defaults_to_empty_content(sandbox):
    create_file("downloads", "empty.txt")
    assert (sandbox["downloads"] / "empty.txt").read_text(encoding="utf-8") == ""


def test_create_file_refuses_to_overwrite_an_existing_file(sandbox):
    (sandbox["downloads"] / "todo.txt").write_text("original", encoding="utf-8")
    with pytest.raises(FileOpsError, match="already exists"):
        create_file("downloads", "todo.txt", content="clobbered")
    # Original content must survive the refused write.
    assert (sandbox["downloads"] / "todo.txt").read_text(encoding="utf-8") == "original"


def test_list_folder_returns_sorted_names(sandbox):
    (sandbox["downloads"] / "b.txt").write_text("", encoding="utf-8")
    (sandbox["downloads"] / "a.txt").write_text("", encoding="utf-8")
    assert list_folder("downloads") == ["a.txt", "b.txt"]


def test_list_folder_marks_subfolders_with_a_trailing_slash(sandbox):
    (sandbox["downloads"] / "sub").mkdir()
    (sandbox["downloads"] / "file.txt").write_text("", encoding="utf-8")
    assert list_folder("downloads") == ["file.txt", "sub/"]


def test_list_folder_of_an_empty_folder_returns_empty_list(sandbox):
    assert list_folder("documents") == []


def test_read_file_returns_the_file_contents(sandbox):
    (sandbox["documents"] / "notes.txt").write_text("hello world", encoding="utf-8")
    assert read_file("documents", "notes.txt") == "hello world"


def test_read_file_collapses_whitespace_like_browser_read_page(sandbox):
    (sandbox["documents"] / "notes.txt").write_text("hello\n\nworld   again", encoding="utf-8")
    assert read_file("documents", "notes.txt") == "hello world again"


def test_read_file_truncates_long_content(sandbox):
    (sandbox["documents"] / "big.txt").write_text("word " * 1000, encoding="utf-8")
    text = read_file("documents", "big.txt", max_chars=50)
    assert len(text) <= 53  # 50 + "..."
    assert text.endswith("...")


def test_read_file_raises_when_the_file_does_not_exist(sandbox):
    with pytest.raises(FileOpsError, match="was not found"):
        read_file("documents", "missing.txt")


def test_read_file_raises_when_the_name_is_actually_a_folder(sandbox):
    (sandbox["documents"] / "afolder").mkdir()
    with pytest.raises(FileOpsError, match="was not found"):
        read_file("documents", "afolder")


def test_move_file_relocates_the_file(sandbox):
    (sandbox["downloads"] / "todo.txt").write_text("buy milk", encoding="utf-8")
    result = move_file("todo.txt", "downloads", "documents")
    assert not (sandbox["downloads"] / "todo.txt").exists()
    assert (sandbox["documents"] / "todo.txt").read_text(encoding="utf-8") == "buy milk"
    assert result == str(sandbox["documents"] / "todo.txt")


def test_move_file_raises_when_source_does_not_exist(sandbox):
    with pytest.raises(FileOpsError, match="was not found"):
        move_file("missing.txt", "downloads", "documents")


def test_move_file_refuses_to_overwrite_an_existing_destination(sandbox):
    (sandbox["downloads"] / "todo.txt").write_text("source", encoding="utf-8")
    (sandbox["documents"] / "todo.txt").write_text("already here", encoding="utf-8")
    with pytest.raises(FileOpsError, match="already exists"):
        move_file("todo.txt", "downloads", "documents")
    # Neither file may be touched by a refused move.
    assert (sandbox["downloads"] / "todo.txt").read_text(encoding="utf-8") == "source"
    assert (sandbox["documents"] / "todo.txt").read_text(encoding="utf-8") == "already here"


def test_move_file_rejects_an_unapproved_destination(sandbox):
    (sandbox["downloads"] / "todo.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FileOpsError, match="not an approved folder"):
        move_file("todo.txt", "downloads", "system32")
    # The file must stay exactly where it was.
    assert (sandbox["downloads"] / "todo.txt").exists()


# =====================================================================
# NO DELETE anywhere
# =====================================================================

def test_no_delete_function_exists_in_files_tools():
    public_names = [n for n in dir(tools_mod) if not n.startswith("_")]
    assert not any("delete" in n.lower() or "remove" in n.lower() for n in public_names)


def test_delete_file_permission_is_unchanged_and_still_blocked():
    assert DEFAULT_TOOL_LEVELS["delete_file"] == PermissionLevel.CONFIRM_REQUIRED


def test_no_new_permission_entry_mentions_delete():
    assert not any("delete" in key.lower() for key in DEFAULT_TOOL_LEVELS if key.startswith("file_"))


@pytest.mark.parametrize(
    "transcript",
    [
        "delete todo.txt from downloads",
        "delete the file notes in documents",
        "remove todo.txt from downloads",
        "delete notes",
    ],
)
def test_no_spoken_phrase_can_trigger_a_delete(transcript):
    command, match = find_command(transcript)
    assert command is None


# =====================================================================
# COMMAND_REGISTRY -- pattern matching (no filesystem, no real context)
# =====================================================================

@pytest.mark.parametrize(
    "transcript,expected_name,expected_groups",
    [
        (
            "create a folder called notes in documents",
            "file_create_folder",
            {"name": "notes", "location": "documents"},
        ),
        (
            # normalize() lowercases the whole transcript before matching
            # (same as it already does for browser_search's query group),
            # so a captured name/location comes out lowercased regardless
            # of how it was spoken -- not a Phase 7-specific behavior.
            "create a new folder called Notes in Documents",
            "file_create_folder",
            {"name": "notes", "location": "documents"},
        ),
        (
            "create a file called todo.txt in downloads",
            "file_create",
            {"name": "todo.txt", "location": "downloads"},
        ),
        ("list files in downloads", "file_list", {"location": "downloads"}),
        ("list the files in downloads", "file_list", {"location": "downloads"}),
        ("what's in documents", "file_list", {"location": "documents"}),
        ("what files are in desktop", "file_list", {"location": "desktop"}),
        (
            "read file todo.txt in downloads",
            "file_read",
            {"name": "todo.txt", "location": "downloads"},
        ),
        (
            "move report.docx from downloads to documents",
            "file_move",
            {"name": "report.docx", "source": "downloads", "dest": "documents"},
        ),
    ],
)
def test_registry_matches_each_file_command(transcript, expected_name, expected_groups):
    command, match = find_command(transcript)
    assert command is not None, f"nothing matched {transcript!r}"
    assert command.name == expected_name
    got = match.groupdict()
    for key, value in expected_groups.items():
        assert got.get(key) == value


def test_file_commands_are_appended_after_every_earlier_command():
    names = [c.name for c in COMMAND_REGISTRY]
    file_names = {"file_create_folder", "file_create", "file_list", "file_read", "file_move"}
    first_file_index = min(i for i, n in enumerate(names) if n in file_names)
    earlier = set(names[:first_file_index])
    assert not (earlier & file_names)
    # every earlier (Phase 1-6) command name is still present, unmoved
    assert "browser_get_info" in earlier
    assert "open_chrome" in earlier


@pytest.mark.parametrize(
    "name,permission",
    [
        ("file_create_folder", PermissionLevel.LOW_RISK),
        ("file_create", PermissionLevel.LOW_RISK),
        ("file_list", PermissionLevel.SAFE),
        ("file_read", PermissionLevel.SAFE),
        ("file_move", PermissionLevel.LOW_RISK),
    ],
)
def test_each_file_command_has_the_expected_permission_level(name, permission):
    command = next(c for c in COMMAND_REGISTRY if c.name == name)
    assert command.permission == permission
    assert DEFAULT_TOOL_LEVELS[name] == permission
    assert not command.permission.requires_confirmation


# --------------------- regression: Phase 1-6 phrasing unchanged ---------------------

@pytest.mark.parametrize(
    "transcript,expected_name",
    [
        ("open chrome", "open_chrome"),
        ("open downloads", "open_downloads"),
        ("open the file explorer", "open_file_explorer"),
        ("what's the time", "tell_time"),
        ("system status", "system_status"),
        ("battery status", "battery_status"),
        ("open the browser", "browser_open"),
        ("close the browser", "browser_close"),
        ("go to youtube", "browser_navigate"),
        ("search for cats", "browser_search"),
        ("read the page", "browser_read_page"),
        ("scroll down", "browser_scroll_down"),
        ("scroll up", "browser_scroll_up"),
        ("page info", "browser_get_info"),
    ],
)
def test_phase7_addition_does_not_change_any_earlier_command_match(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == expected_name


# =====================================================================
# Handlers -- via execute_command()/FakeContext (no real filesystem)
# =====================================================================

def test_handler_create_folder_calls_context_and_speaks_confirmation():
    # normalize() lowercases the whole transcript before matching (see
    # the comment on test_registry_matches_each_file_command above), so
    # "Notes" comes back as "notes" here -- expected, not a bug.
    result, ctx = _run("create a folder called Notes in Documents")
    assert result.ok
    assert ctx.created_folders == [("documents", "notes")]
    assert result.response == 'Created a folder called "notes" in documents.'


def test_handler_create_file_calls_context_and_speaks_confirmation():
    result, ctx = _run("create a file called todo.txt in Downloads")
    assert result.ok
    assert ctx.created_files == [("downloads", "todo.txt")]
    assert result.response == 'Created a file called "todo.txt" in downloads.'


def test_handler_list_speaks_every_entry_when_few():
    result, ctx = _run("list files in downloads")
    assert result.ok
    assert ctx.listed == ["downloads"]
    assert result.response == "Downloads contains: a.txt, b.txt."


def test_handler_list_speaks_empty_folder_clearly():
    ctx = FakeContext()
    ctx._list_result = []
    result, ctx = _run("list files in documents", ctx)
    assert result.response == "Documents is empty."


def test_handler_list_summarizes_when_many_entries():
    ctx = FakeContext()
    ctx._list_result = [f"file{i}.txt" for i in range(15)]
    result, _ = _run("list files in downloads", ctx)
    assert "and 5 more" in result.response
    assert result.response.count(".txt") == 10


def test_handler_read_speaks_the_file_contents():
    result, ctx = _run("read file todo.txt in downloads")
    assert result.ok
    assert ctx.read_calls == [("downloads", "todo.txt")]
    assert result.response == "file body text"


def test_handler_read_speaks_clearly_when_file_is_empty():
    ctx = FakeContext()
    ctx._read_result = ""
    result, _ = _run("read file empty.txt in downloads", ctx)
    assert result.response == '"empty.txt" appears to be empty.'


def test_handler_move_calls_context_and_speaks_confirmation():
    result, ctx = _run("move report.docx from downloads to documents")
    assert result.ok
    assert ctx.moved == [("report.docx", "downloads", "documents")]
    assert result.response == 'Moved "report.docx" from downloads to documents.'


def test_a_refused_operation_becomes_a_spoken_error_not_a_crash():
    from app.files.tools import FileOpsError as _FileOpsError

    class RefusingContext(FakeContext):
        def file_create(self, location, name):
            raise _FileOpsError(f'"{name}" already exists in {location}.')

    result, _ = _run("create a file called todo.txt in downloads", RefusingContext())
    assert not result.ok
    assert "already exists" in result.error


def test_end_to_end_with_the_real_default_context_and_a_real_tmp_sandbox(monkeypatch, tmp_path):
    """One true end-to-end pass: real app/files/tools.py functions,
    wired through the real default_context(), against a tmp_path
    sandbox instead of the real Desktop/Documents/Downloads."""
    documents = tmp_path / "documents"
    documents.mkdir()
    monkeypatch.setattr(tools_mod, "_approved_folders", lambda: {"documents": documents})

    result = execute_command("create a file called hello.txt in documents")
    assert result.ok, result.error
    assert (documents / "hello.txt").exists()

    result = execute_command("read file hello.txt in documents")
    assert result.ok
    assert result.response == '"hello.txt" appears to be empty.'

    result = execute_command("list files in documents")
    assert result.ok
    assert "hello.txt" in result.response
