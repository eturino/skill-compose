import hashlib
import subprocess
from pathlib import Path

import pytest

from skill_compose.domain import Recipe, Source, ToolError
from skill_compose.repositories import store
from skill_compose.repositories.git import GitUpstream
from skill_compose.repositories.runners import ClaudeRunner, ScriptRunner


def git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.test"]
    command = ["git", *identity, *args]
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True).stdout


def commit_file(repo: Path, name: str, text: str) -> None:
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    git(repo, "add", ".")
    git(repo, "commit", "-m", f"change {name}")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-b", "main")
    commit_file(origin, "skills/a/SKILL.md", "first\n")
    return origin


def tree_of(repo: Path, spec: str) -> str:
    return git(repo, "rev-parse", spec).strip()


def test_tree_sha_matches_git(tmp_path: Path, repo: Path) -> None:
    upstream = GitUpstream(tmp_path / "cache")

    assert upstream.tree_sha(str(repo), "main", "skills/a") == tree_of(repo, "main:skills/a")


def test_tree_sha_is_none_for_a_missing_path(tmp_path: Path, repo: Path) -> None:
    upstream = GitUpstream(tmp_path / "cache")

    assert upstream.tree_sha(str(repo), "main", "skills/nope") is None


def test_a_new_run_sees_a_new_upstream_commit(tmp_path: Path, repo: Path) -> None:
    GitUpstream(tmp_path / "cache").tree_sha(str(repo), "main", "skills/a")
    commit_file(repo, "skills/a/SKILL.md", "second\n")

    result = GitUpstream(tmp_path / "cache").tree_sha(str(repo), "main", "skills/a")

    assert result == tree_of(repo, "main:skills/a")


def test_a_caller_git_dir_does_not_redirect_the_cache(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caller = tmp_path / "caller"
    caller.mkdir()
    git(caller, "init", "-b", "main")
    commit_file(caller, "x.txt", "x\n")
    git(caller, "branch", "unpushed")
    GitUpstream(tmp_path / "cache").tree_sha(str(repo), "main", "skills/a")
    # A git hook runs with GIT_DIR set to the repo that fired it.
    monkeypatch.setenv("GIT_DIR", str(caller / ".git"))

    GitUpstream(tmp_path / "cache").tree_sha(str(repo), "main", "skills/a")

    assert git(caller, "branch", "--list", "unpushed").strip() == "unpushed"


def test_diff_shows_the_change_between_two_trees(tmp_path: Path, repo: Path) -> None:
    old = tree_of(repo, "main:skills/a")
    commit_file(repo, "skills/a/SKILL.md", "second\n")
    new = tree_of(repo, "main:skills/a")

    result = GitUpstream(tmp_path / "cache").diff(str(repo), old, new)

    assert "-first" in result
    assert "+second" in result


def test_read_files_returns_a_tree_and_skips_binary(tmp_path: Path, repo: Path) -> None:
    (repo / "skills/a/image.bin").write_bytes(b"\xff\xfe\x00")
    commit_file(repo, "skills/a/refs/more.md", "more\n")
    sha = tree_of(repo, "main:skills/a")

    result = GitUpstream(tmp_path / "cache").read_files(str(repo), sha, "skills/a")

    assert result == {"SKILL.md": "first\n", "refs/more.md": "more\n"}


def test_read_files_handles_a_source_that_pins_one_file(tmp_path: Path, repo: Path) -> None:
    sha = tree_of(repo, "main:skills/a/SKILL.md")

    result = GitUpstream(tmp_path / "cache").read_files(str(repo), sha, "skills/a/SKILL.md")

    assert result == {"SKILL.md": "first\n"}


def test_a_failed_clone_raises_with_stderr_and_leaves_no_cache(tmp_path: Path) -> None:
    upstream = GitUpstream(tmp_path / "cache")

    with pytest.raises(ToolError, match="failed"):
        upstream.tree_sha(str(tmp_path / "nowhere"), "main", "x")

    assert list((tmp_path / "cache" / "repos").iterdir()) == []


def test_a_clone_left_partial_by_a_killed_run_is_replaced(tmp_path: Path, repo: Path) -> None:
    digest = hashlib.sha256(str(repo).encode()).hexdigest()[:16]
    stale = tmp_path / "cache" / "repos" / f"{digest}.partial"
    stale.mkdir(parents=True)
    (stale / "junk").write_text("left by a killed clone")
    upstream = GitUpstream(tmp_path / "cache")

    assert upstream.tree_sha(str(repo), "main", "skills/a") == tree_of(repo, "main:skills/a")


def fake_claude(tmp_path: Path, body: str) -> str:
    script = tmp_path / "claude"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    return str(script)


def test_runner_passes_the_prompt_on_stdin_and_returns_stdout(tmp_path: Path) -> None:
    runner = ClaudeRunner(fake_claude(tmp_path, "cat"))

    assert runner.run("hello", "haiku") == "hello"


def test_runner_gives_the_agent_no_tools_mcp_servers_or_skills(tmp_path: Path) -> None:
    runner = ClaudeRunner(fake_claude(tmp_path, 'echo "$@"'))

    # Pinned on purpose: these flags are what keeps an agent that reads untrusted text harmless.
    assert runner.run("", "haiku") == (
        "-p --model haiku --tools  --safe-mode --strict-mcp-config --disable-slash-commands "
        "--no-session-persistence --output-format text\n"
    )


def test_runner_raises_on_a_nonzero_exit(tmp_path: Path) -> None:
    runner = ClaudeRunner(fake_claude(tmp_path, "echo boom >&2; exit 3"))

    with pytest.raises(ToolError, match="boom"):
        runner.run("x", "haiku")


def test_script_runner_passes_the_model_as_its_argument_and_the_prompt_on_stdin(
    tmp_path: Path,
) -> None:
    runner = ScriptRunner(Path(fake_claude(tmp_path, 'echo "$1"; cat')))

    assert runner.run("hello", "haiku") == "haiku\nhello"


def test_script_runner_runs_a_script_given_relative_to_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_claude(tmp_path, "cat")
    monkeypatch.chdir(tmp_path)

    assert ScriptRunner(Path("./claude")).run("hello", "haiku") == "hello"


def test_script_runner_raises_when_the_script_cannot_run(tmp_path: Path) -> None:
    script = tmp_path / "agent"
    script.write_text("#!/bin/sh\n")

    with pytest.raises(ToolError, match="agent failed"):
        ScriptRunner(script).run("x", "haiku")


def test_recipe_round_trips_awkward_text(tmp_path: Path) -> None:
    recipe = Recipe(
        brief='two\nlines with "quotes", a \\ backslash and ñ\x7f',
        feedback=("a note",),
        sources=(
            Source("r", "main", "p", "d" * 40, "base"),
            Source("r2", "HEAD", "", None, ""),
        ),
    )

    store.save_recipe(tmp_path, recipe)

    assert store.load_recipe(tmp_path) == recipe


def test_an_empty_tree_sha_reads_as_unpinned(tmp_path: Path) -> None:
    (tmp_path / "compose.toml").write_text(
        '[[source]]\nrepo = "r"\nref = "main"\npath = "p"\ntree-sha = ""\n'
    )

    assert store.load_recipe(tmp_path).sources[0].tree_sha is None


def test_a_recipe_without_sources_is_a_tool_error(tmp_path: Path) -> None:
    (tmp_path / "compose.toml").write_text('brief = "x"\n')

    with pytest.raises(ToolError, match="cannot read recipe"):
        store.load_recipe(tmp_path)


def test_add_to_catalog_keeps_the_model_and_is_idempotent(tmp_path: Path) -> None:
    catalog = tmp_path / "skill-compose.toml"
    catalog.write_text('model = "opus"\nskills = []\n')

    store.add_to_catalog(catalog, Path("/a/b"))
    store.add_to_catalog(catalog, Path("/a/b"))

    assert store.load_catalog(catalog) == store.Catalog("opus", (Path("/a/b"),))


def test_a_recipe_that_is_not_utf8_is_a_tool_error(tmp_path: Path) -> None:
    (tmp_path / "compose.toml").write_bytes(b'brief = "\xff"\n')

    with pytest.raises(ToolError, match="cannot read recipe"):
        store.load_recipe(tmp_path)


def test_a_catalog_that_is_not_utf8_is_a_tool_error(tmp_path: Path) -> None:
    catalog = tmp_path / "skill-compose.toml"
    catalog.write_bytes(b'model = "\xff"\n')

    with pytest.raises(ToolError, match="cannot read catalog"):
        store.load_catalog(catalog)


def test_add_to_catalog_leaves_comments_keys_and_home_paths_as_written(tmp_path: Path) -> None:
    catalog = tmp_path / "skill-compose.toml"
    catalog.write_text(
        '# my skills\nmodel = "opus"  # cheap enough\nskills = [\n    "~/skills/x",  # old\n]\n'
        "\n[later]\nkey = 1\n"
    )

    store.add_to_catalog(catalog, Path("/a/b"))

    assert catalog.read_text() == (
        '# my skills\nmodel = "opus"  # cheap enough\nskills = [\n    "~/skills/x",  # old\n'
        '    "/a/b",\n]\n\n[later]\nkey = 1\n'
    )


def test_add_to_catalog_extends_a_one_line_list(tmp_path: Path) -> None:
    catalog = tmp_path / "skill-compose.toml"
    catalog.write_text('skills = ["/a"]\n')

    store.add_to_catalog(catalog, Path("/b"))

    assert catalog.read_text() == 'skills = ["/a", "/b"]\n'


def test_add_to_catalog_adds_the_list_when_the_catalog_has_none(tmp_path: Path) -> None:
    catalog = tmp_path / "skill-compose.toml"
    catalog.write_text('model = "opus"\n')

    store.add_to_catalog(catalog, Path("/a"))

    assert catalog.read_text() == 'skills = [\n    "/a",\n]\nmodel = "opus"\n'


def test_add_to_catalog_writes_a_folder_under_home_with_a_tilde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    catalog = tmp_path / "skill-compose.toml"

    store.add_to_catalog(catalog, tmp_path / "skills" / "y")

    assert catalog.read_text() == 'skills = [\n    "~/skills/y",\n]\n'


def test_add_to_catalog_of_a_folder_listed_with_a_tilde_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    catalog = tmp_path / "skill-compose.toml"
    catalog.write_text('skills = ["~/skills/x"]  # mine\n')

    store.add_to_catalog(catalog, tmp_path / "skills" / "x")

    assert catalog.read_text() == 'skills = ["~/skills/x"]  # mine\n'
