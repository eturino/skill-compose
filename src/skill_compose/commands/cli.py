import argparse
import json
import sys
from collections.abc import Callable, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Never

from skill_compose.domain import (
    Batch,
    ComposeResult,
    Judgement,
    SkillStatus,
    SourceStatus,
    ToolError,
)
from skill_compose.repositories.git import GitUpstream
from skill_compose.repositories.runners import ClaudeRunner, ScriptRunner
from skill_compose.services.compose import ComposeService, repos_of
from skill_compose.settings import load_settings

CONTRACT_VERSION = 1
EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2
# Control characters in the visible form cat -v uses: ESC is ^[. Newline and tab stay.
VISIBLE = {
    **{code: f"^{chr(code ^ 0x40)}" for code in (*range(0x20), 0x7F) if chr(code) not in "\n\t"},
    **{code: f"\\x{code:02x}" for code in range(0x80, 0xA0)},
}


def main(argv: Sequence[str] | None = None, service: ComposeService | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "compose" and args.skill is None and not args.update:
        parser.error("compose needs a skill, unless --update runs over the catalog")
    chosen = service or _default_service(args.runner)
    try:
        return _dispatch(args, chosen)
    except ToolError as error:
        print(f"skill-compose: {error}", file=sys.stderr)
        return EXIT_ERROR


def status_payload(skills: Sequence[SkillStatus]) -> dict[str, object]:
    return {
        "version": CONTRACT_VERSION,
        "skills": [
            {
                "name": skill.name,
                "path": str(skill.path),
                "sources": [_source_payload(status) for status in skill.sources],
            }
            for skill in skills
        ],
    }


def _dispatch(args: argparse.Namespace, service: ComposeService) -> int:
    command: str = args.command
    folder: str | None = args.skill
    if getattr(args, "trust_recipe", False) and folder is not None:
        trusted = service.trust(folder)
        print(f"trusted {trusted.path}: it clones {repos_of(trusted.recipe)}", file=sys.stderr)
    match command:
        case "status":
            return _batch(service.status(args.skill), lambda r: _status(r, as_json=args.json))
        case "diff":
            return _diff(args.skill, service)
        case "eval":
            run = service.evaluate(args.skill, args.model)
            return _batch(run, lambda r: _eval(r, as_json=args.json))
        case "accept":
            return _accept(args.skill, service)
        case "compose":
            return _compose(args, service)
        case "adopt":
            return _adopt(args.skill, service)
        case _:
            raise ToolError(f"unknown command {command}")


def _diff(skill: str, service: ComposeService) -> int:
    diffs = service.diff(skill)
    for item in diffs:
        _print_source_line(item.skill, item.status)
        print(_visible(item.text))
    if not diffs:
        print(f"{skill}: no upstream changes", file=sys.stderr)
    return EXIT_FINDINGS if diffs else EXIT_CLEAN


def _accept(skill: str, service: ComposeService) -> int:
    repinned = service.accept(skill)
    for status in repinned:
        source = status.source
        print(
            f"{skill} pinned {source.repo} {source.path} "
            f"{source.tree_sha or '-'} -> {status.upstream}"
        )
    if not repinned:
        print(f"{skill}: nothing to pin", file=sys.stderr)
    return EXIT_CLEAN


def _adopt(skill: str, service: ComposeService) -> int:
    result = service.adopt(skill)
    print(f"{result.skill} adopted at {result.path}")
    for source in result.sources:
        print(f"{result.skill} source {source.repo} {source.ref} {source.path} {source.tree_sha}")
    if result.removal_command:
        print(f"to remove the npx skills install, run: {result.removal_command}", file=sys.stderr)
        print(
            "warning: that command also deletes the installed copies and any links to them. "
            f"Run it first, then point your agents at {result.path}",
            file=sys.stderr,
        )
    return EXIT_CLEAN


def _status(skills: Sequence[SkillStatus], *, as_json: bool) -> int:
    if as_json:
        print(json.dumps(status_payload(skills), indent=2))
    elif not skills:
        print("skill-compose: the catalog is empty", file=sys.stderr)
    for skill in skills if not as_json else ():
        for status in skill.sources:
            _print_source_line(skill.name, status)
    findings = any(_is_finding(s) for skill in skills for s in skill.sources)
    return EXIT_FINDINGS if findings else EXIT_CLEAN


def _eval(judgements: Sequence[Judgement], *, as_json: bool) -> int:
    if as_json:
        payload = {
            "version": CONTRACT_VERSION,
            "judgements": [
                {
                    "skill": item.skill,
                    "source": _source_payload(item.status),
                    "verdict": item.verdict,
                    "reason": item.reason,
                    "cached": item.cached,
                }
                for item in judgements
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        for item in judgements:
            source = item.status.source
            cached = " (cached)" if item.cached else ""
            verdict = item.verdict or item.status.state
            reason = _visible(item.reason)
            print(f"{item.skill} {source.repo} {source.path}: {verdict}{cached}: {reason}")
        if not judgements:
            print("skill-compose: no upstream changes to judge", file=sys.stderr)
    return EXIT_FINDINGS if judgements else EXIT_CLEAN


def _compose(args: argparse.Namespace, service: ComposeService) -> int:
    reviewer: bool = args.with_reviewer
    if args.update:
        return _batch(
            service.update(args.skill, with_reviewer=reviewer, model=args.model),
            lambda results: _print_composed(results, update=True),
        )
    if args.feedback is not None:
        results = [
            service.revise(args.skill, args.feedback, with_reviewer=reviewer, model=args.model)
        ]
    else:
        results = [service.draft(args.skill, with_reviewer=reviewer, model=args.model)]
    return _print_composed(results, update=False)


def _print_composed(results: Sequence[ComposeResult], *, update: bool) -> int:
    if not results:
        print("skill-compose: the catalog is empty", file=sys.stderr)
    for result in results:
        _print_compose(result, update=update)
    return EXIT_FINDINGS if any(r.open_points for r in results) else EXIT_CLEAN


def _batch[T](run: Batch[T], show: Callable[[Sequence[T]], int]) -> int:
    # With every skill broken, the result printer would report an empty catalog.
    code = show(run.results) if run.results or not run.errors else EXIT_ERROR
    for error in run.errors:
        print(f"skill-compose: {error}", file=sys.stderr)
    return EXIT_ERROR if run.errors else code


def _print_compose(result: ComposeResult, *, update: bool) -> None:
    if result.written:
        print(f"{result.skill} wrote {', '.join(result.written)} in {result.rounds} round(s)")
        if result.created:
            print(f"{result.skill} new files: {', '.join(result.created)}")
    elif update:
        print(f"{result.skill}: draft unchanged, run accept to re-pin any upstream change")
    else:
        print(f"{result.skill}: draft unchanged")
    for point in result.open_points:
        print(f"{result.skill} open reviewer point: {_visible(point)}")


def _visible(text: str) -> str:
    # Upstream and agent text can carry escapes that erase lines in a terminal. A pipe gets the
    # text as it is, because a pager or a script handles it.
    if not sys.stdout.isatty():
        return text
    return text.translate(VISIBLE)


def _print_source_line(skill: str, status: SourceStatus) -> None:
    source = status.source
    print(
        f"{skill} {status.state} {source.repo} {source.path} "
        f"{source.tree_sha or '-'} -> {status.upstream or '-'}"
    )


def _is_finding(status: SourceStatus) -> bool:
    match status.state:
        case "current":
            return False
        case "changed" | "gone" | "unpinned":
            return True
        case _:
            _never: Never = status.state
            return _never


def _source_payload(status: SourceStatus) -> dict[str, object]:
    source = status.source
    return {
        "repo": source.repo,
        "ref": source.ref,
        "path": source.path,
        "role": source.role,
        "pinned": source.tree_sha,
        "upstream": status.upstream,
        "state": status.state,
    }


def _default_service(runner: Path | None) -> ComposeService:
    settings = load_settings()
    agent = ClaudeRunner() if runner is None else ScriptRunner(runner)
    return ComposeService(settings, GitUpstream(settings.cache_dir), agent)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skill-compose", description="Compose agent skills from tracked upstream sources."
    )
    parser.add_argument(
        "--version", action="version", version=f"skill-compose {version('skill-compose')}"
    )
    parser.set_defaults(runner=None)
    commands = parser.add_subparsers(dest="command", required=True)

    status = commands.add_parser("status", help="list sources whose upstream changed")
    status.add_argument("skill", nargs="?", help="skill path or catalog name, default all")
    status.add_argument("--json", action="store_true", help="versioned output for callers")

    diff = commands.add_parser("diff", help="show upstream changes of one skill")
    diff.add_argument("skill")

    evaluate = commands.add_parser("eval", help="agent verdict per upstream change")
    evaluate.add_argument("skill", nargs="?", help="skill path or catalog name, default all")
    evaluate.add_argument("--json", action="store_true", help="versioned output for callers")
    evaluate.add_argument("--model", help="agent model, default from the catalog")
    evaluate.add_argument("--runner", type=Path, help="agent script instead of claude, see README")

    accept = commands.add_parser("accept", help="re-pin a skill's sources to upstream")
    accept.add_argument("skill")

    compose = commands.add_parser("compose", help="draft, revise or update a skill")
    compose.add_argument("skill", nargs="?", help="skill path or catalog name")
    mode = compose.add_mutually_exclusive_group()
    mode.add_argument("--feedback", help="revise the current draft and record this note")
    mode.add_argument("--update", action="store_true", help="fold adopted upstream changes in")
    compose.add_argument("--with-reviewer", action="store_true", help="drafter and reviewer pair")
    compose.add_argument("--model", help="agent model, default from the catalog")
    compose.add_argument("--runner", type=Path, help="agent script instead of claude, see README")

    for command in (status, diff, evaluate, accept, compose):
        command.add_argument(
            "--trust-recipe",
            action="store_true",
            help="add a folder outside the catalog after checking the repos its recipe clones",
        )

    adopt = commands.add_parser("adopt", help="bring a fork or an npx skills install under compose")
    adopt.add_argument("skill", help="skill path, custom skill name or lock file name")
    return parser
