import json
import tomllib
from pathlib import Path

import pytest
from fakes import NEW, OLD, FakeUpstream, ScriptedRunner, make_settings

from skill_compose.commands.cli import main
from skill_compose.domain import Recipe, Source
from skill_compose.repositories import store
from skill_compose.services.compose import ComposeService

REPO = "https://example.test/up.git"


ESCAPES = "\x1b[1A\x1b[2K"


def make_service(tmp_path: Path, *replies: str, diff: str = "+line") -> tuple[ComposeService, Path]:
    folder = tmp_path / "x"
    folder.mkdir()
    source = Source(REPO, "main", "skills/a", OLD, "base")
    store.save_recipe(folder, Recipe(brief="b", feedback=(), sources=(source,)))
    store.add_to_catalog(make_settings(tmp_path).catalog, folder.resolve())
    upstream = FakeUpstream()
    upstream.trees[(REPO, "main", "skills/a")] = NEW
    upstream.diffs[(REPO, OLD, NEW)] = diff
    return ComposeService(make_settings(tmp_path), upstream, ScriptedRunner(*replies)), folder


def test_status_json_is_the_versioned_caller_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, folder = make_service(tmp_path)

    code = main(["status", str(folder), "--json"], service)

    assert code == 1
    assert json.loads(capsys.readouterr().out) == {
        "version": 1,
        "skills": [
            {
                "name": "x",
                "path": str(folder.resolve()),
                "sources": [
                    {
                        "repo": REPO,
                        "ref": "main",
                        "path": "skills/a",
                        "role": "base",
                        "pinned": OLD,
                        "upstream": NEW,
                        "state": "changed",
                    }
                ],
            }
        ],
    }


def test_status_is_clean_after_accept(tmp_path: Path) -> None:
    service, folder = make_service(tmp_path)
    main(["diff", str(folder)], service)
    main(["accept", str(folder)], service)

    assert main(["status", str(folder)], service) == 0


def test_a_tool_error_exits_two_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, _ = make_service(tmp_path)

    code = main(["status", "missing"], service)

    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    assert "missing" in captured.err


def test_a_broken_catalog_entry_is_one_error_line_and_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, _ = make_service(tmp_path)
    store.add_to_catalog(make_settings(tmp_path).catalog, tmp_path / "deleted")

    code = main(["status"], service)

    captured = capsys.readouterr()
    assert (code, captured.out) == (2, f"x changed {REPO} skills/a {OLD} -> {NEW}\n")
    assert captured.err.startswith("skill-compose: deleted: cannot read recipe ")
    assert captured.err.count("\n") == 1


def test_a_catalog_with_only_broken_entries_does_not_say_it_is_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, folder = make_service(tmp_path)
    (folder / "compose.toml").unlink()

    main(["status"], service)

    assert "the catalog is empty" not in capsys.readouterr().err


def test_compose_without_skill_or_update_is_a_usage_error(tmp_path: Path) -> None:
    service, _ = make_service(tmp_path)

    with pytest.raises(SystemExit) as raised:
        main(["compose"], service)

    assert raised.value.code == 2


def test_open_reviewer_points_exit_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    reject = json.dumps({"approved": False, "points": ["too long"]})
    draft = json.dumps({"files": {"SKILL.md": "text"}})
    service, folder = make_service(tmp_path, *[draft, reject] * 3)
    (folder / "SKILL.md").write_text(OLD)

    code = main(["compose", str(folder), "--feedback", "n", "--with-reviewer"], service)

    assert code == 1
    assert "open reviewer point: too long" in capsys.readouterr().out


def test_open_reviewer_points_show_when_the_draft_is_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reject = json.dumps({"approved": False, "points": ["too long"]})
    unchanged = json.dumps({"files": {}})
    service, folder = make_service(tmp_path, *[unchanged, reject] * 3)
    (folder / "SKILL.md").write_text(OLD)

    main(["compose", str(folder), "--feedback", "n", "--with-reviewer"], service)

    assert capsys.readouterr().out == ("x: draft unchanged\nx open reviewer point: too long\n")


def test_empty_catalog_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    service, _ = make_service(tmp_path)
    make_settings(tmp_path).catalog.unlink()

    code = main(["status"], service)

    assert (code, capsys.readouterr().err) == (0, "skill-compose: the catalog is empty\n")


def test_adopt_prints_the_resolved_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, _ = make_service(tmp_path)
    folder = tmp_path / "fork"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        f"---\nmetadata:\n  github-repo: own/rep\n  github-ref: main\n  github-path: p\n"
        f"  github-tree-sha: {OLD}\n---\n"
    )

    code = main(["adopt", str(folder)], service)

    assert code == 0
    assert f"fork source own/rep main p {OLD}" in capsys.readouterr().out


def test_adopt_of_an_npx_install_warns_the_removal_deletes_the_links(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = make_settings(tmp_path)
    installed = settings.installed_skills / "grilling"
    installed.mkdir(parents=True)
    (installed / "SKILL.md").write_text("installed body")
    entry = {
        "sourceUrl": "https://github.com/own/rep.git",
        "skillPath": "skills/grilling/SKILL.md",
        "skillFolderHash": OLD,
    }
    settings.skill_lock.write_text(json.dumps({"skills": {"grilling": entry}}))
    service = ComposeService(settings, FakeUpstream(), ScriptedRunner())

    main(["adopt", "grilling"], service)

    adopted = (settings.custom_skills / "grilling").resolve()
    assert capsys.readouterr().err == (
        "to remove the npx skills install, run: npx skills remove --global grilling\n"
        "warning: that command also deletes the installed copies and any links to them. "
        f"Run it first, then point your agents at {adopted}\n"
    )


def test_trust_recipe_lets_a_new_folder_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = make_settings(tmp_path)
    folder = tmp_path / "new"
    folder.mkdir()
    recipe = Recipe(brief="b", feedback=(), sources=(Source(REPO, "main", "p", OLD, ""),))
    store.save_recipe(folder, recipe)
    service = ComposeService(settings, FakeUpstream(), ScriptedRunner())

    assert main(["status", str(folder)], service) == 2
    main(["status", str(folder), "--trust-recipe"], service)

    assert f"trusted {folder.resolve()}: it clones {REPO}" in capsys.readouterr().err
    assert main(["status", str(folder)], service) == 1


def test_compose_lists_new_files_on_their_own_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    draft = json.dumps({"files": {"SKILL.md": "text", "scripts/new.py": "x"}})
    service, folder = make_service(tmp_path, draft)
    (folder / "SKILL.md").write_text(OLD)

    main(["compose", str(folder), "--feedback", "n"], service)

    assert capsys.readouterr().out == (
        "x wrote SKILL.md, scripts/new.py in 1 round(s)\nx new files: scripts/new.py\n"
    )


def test_diff_on_a_terminal_shows_upstream_control_characters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    service, folder = make_service(tmp_path, diff=f"+line{ESCAPES}\r\n\t+next")
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    main(["diff", str(folder)], service)

    assert capsys.readouterr().out.endswith("+line^[[1A^[[2K^M\n\t+next\n")


def test_diff_into_a_pipe_keeps_the_upstream_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, folder = make_service(tmp_path, diff=f"+line{ESCAPES}")

    main(["diff", str(folder)], service)

    assert capsys.readouterr().out.endswith(f"+line{ESCAPES}\n")


def test_eval_on_a_terminal_shows_control_characters_in_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    reply = json.dumps({"verdict": "skip", "reason": f"fine{ESCAPES}"})
    service, folder = make_service(tmp_path, reply)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    main(["eval", str(folder)], service)

    assert capsys.readouterr().out.endswith(": skip: fine^[[1A^[[2K\n")


def test_a_reviewer_point_on_a_terminal_shows_control_characters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    reject = json.dumps({"approved": False, "points": [f"long{ESCAPES}"]})
    unchanged = json.dumps({"files": {}})
    service, folder = make_service(tmp_path, *[unchanged, reject] * 3)
    (folder / "SKILL.md").write_text(OLD)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    main(["compose", str(folder), "--feedback", "n", "--with-reviewer"], service)

    assert capsys.readouterr().out.endswith("x open reviewer point: long^[[1A^[[2K\n")


def test_version_prints_the_version_in_pyproject(capsys: pytest.CaptureFixture[str]) -> None:
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    expected = tomllib.loads(pyproject.read_text())["project"]["version"]

    with pytest.raises(SystemExit):
        main(["--version"])

    assert capsys.readouterr().out == f"skill-compose {expected}\n"
