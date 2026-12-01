import hashlib
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Never, cast

from skill_compose.domain import (
    GITHUB_URL,
    OWNER_REPO,
    AdoptResult,
    Batch,
    ComposeResult,
    Judgement,
    Recipe,
    Runner,
    Skill,
    SkillStatus,
    Source,
    SourceDiff,
    SourceStatus,
    ToolError,
    Upstream,
    Verdict,
    source_state,
)
from skill_compose.repositories import store
from skill_compose.services import prompts
from skill_compose.settings import Settings

DEFAULT_MODEL = "sonnet"
MAX_REVIEW_ROUNDS = 3
VERDICTS: tuple[Verdict, ...] = ("adopt", "skip", "partial")
JSON_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL)
FORK_URL = re.compile(r"https://github\.com/([^/]+)/([^/]+)/tree/([^/]+)/(.+?)/?")
DOT_GIT = ".git"
# shortcut: reads simple `key: value` lines, enough for these generated keys; use a YAML parser
# if a fork ever writes them as block scalars.
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---", re.DOTALL)
FORK_KEYS = re.compile(
    r"^\s*(forked-from|fork-base-tree|github-repo|github-ref|github-tree-sha|github-path):"
    r"\s*[\"']?(.+?)[\"']?\s*$",
    re.MULTILINE,
)


@dataclass(frozen=True)
class _Task:
    prompt: str
    current: dict[str, str]
    context: str


@dataclass(frozen=True)
class _Review:
    approved: bool
    points: tuple[str, ...]


class ComposeService:
    def __init__(self, settings: Settings, upstream: Upstream, runner: Runner) -> None:
        self._settings = settings
        self._upstream = upstream
        self._runner = runner

    def status(self, skill: str | None) -> Batch[SkillStatus]:
        return self._each(
            skill, lambda item: [SkillStatus(item.name, item.path, self._source_statuses(item))]
        )

    def diff(self, skill: str) -> list[SourceDiff]:
        item = self._resolve(skill)
        return [
            SourceDiff(item.name, status, self._diff_text(item, status))
            for status in self._source_statuses(item)
            if status.state == "changed"
        ]

    def evaluate(self, skill: str | None, model: str | None) -> Batch[Judgement]:
        chosen = self._model(model)
        return self._each(skill, lambda item: self._judge_skill(item, chosen))

    def accept(self, skill: str) -> list[SourceStatus]:
        item = self._resolve(skill)
        statuses = self._source_statuses(item)
        gone = [status.source.repo for status in statuses if status.state == "gone"]
        if gone:
            raise ToolError(f"{item.name}: source gone upstream, fix the recipe by hand: {gone}")
        moved = [status for status in statuses if status.state != "current"]
        # Pin only the tree a diff, an eval or a draft showed, never one pushed since.
        unseen = [s for s in moved if self._reviewed(item, s.source) != s.upstream]
        if unseen:
            details = ", ".join(
                f"{s.source.repo} {s.source.path} reviewed "
                f"{self._reviewed(item, s.source) or 'never'}, upstream {s.upstream}"
                for s in unseen
            )
            raise ToolError(
                f"{item.name}: upstream is not what was last reviewed: {details}. "
                "Run diff or eval again (compose for an unpinned source), then accept"
            )
        if moved:
            pinned = tuple(replace(s.source, tree_sha=s.upstream) for s in statuses)
            store.save_recipe(item.path, replace(item.recipe, sources=pinned))
        return moved

    def draft(self, skill: str, *, with_reviewer: bool, model: str | None) -> ComposeResult:
        item = self._resolve(skill)
        current = store.read_draft(item.path)
        if current and not item.recipe.brief and not item.recipe.feedback:
            # An adopted skill's edits live only in its draft, so a redraft would erase them.
            raise ToolError(
                f"{item.name}: a full redraft needs a brief in compose.toml, "
                "or use --feedback or --update to keep the current draft"
            )
        sources = "\n\n".join(self._source_text(item, source) for source in item.recipe.sources)
        return self._produce(
            item,
            _Task(prompts.draft_prompt(item.name, item.recipe, sources), {}, sources),
            with_reviewer=with_reviewer,
            model=self._model(model),
        )

    def revise(
        self, skill: str, note: str, *, with_reviewer: bool, model: str | None
    ) -> ComposeResult:
        item = self._resolve(skill)
        current = store.read_draft(item.path)
        result = self._produce(
            item,
            _Task(
                prompts.revise_prompt(item.name, item.recipe, current, [note], "Feedback"),
                current,
                f"New feedback: {note}",
            ),
            with_reviewer=with_reviewer,
            model=self._model(model),
        )
        store.save_recipe(item.path, replace(item.recipe, feedback=(*item.recipe.feedback, note)))
        return result

    def update(
        self, skill: str | None, *, with_reviewer: bool, model: str | None
    ) -> Batch[ComposeResult]:
        chosen = self._model(model)
        return self._each(
            skill, lambda item: [self._update_one(item, with_reviewer=with_reviewer, model=chosen)]
        )

    def adopt(self, skill: str) -> AdoptResult:
        path = Path(skill).expanduser()
        local = path if path.is_dir() else self._settings.custom_skills / skill
        if local.is_dir() and local.resolve().parent != self._settings.installed_skills.resolve():
            return self._adopt_fork(local.resolve())
        return self._adopt_installed(path.name if path.is_dir() else skill)

    def trust(self, skill: str) -> Skill:
        path = Path(skill).expanduser()
        if not (path / store.RECIPE_FILE).is_file():
            raise ToolError(f"{skill}: no {store.RECIPE_FILE} there")
        item = Skill(path.resolve(), store.load_recipe(path))
        store.add_to_catalog(self._settings.catalog, item.path)
        return item

    def _update_one(self, item: Skill, *, with_reviewer: bool, model: str) -> ComposeResult:
        current = store.read_draft(item.path)
        blocks: list[str] = []
        for judgement in self._judge_skill(item, model):
            match judgement.verdict:
                case "adopt" | "partial":
                    blocks.append(
                        prompts.change_block(
                            judgement.status.source,
                            self._diff_text(item, judgement.status),
                            judgement.verdict,
                            judgement.reason,
                        )
                    )
                case "skip" | None:
                    continue
                case _:
                    _never: Never = judgement.verdict
        if not blocks:
            return ComposeResult(item.name, (), (), 0, ())
        changes = "\n\n".join(blocks)
        return self._produce(
            item,
            _Task(
                prompts.update_prompt(item.name, item.recipe, current, changes), current, changes
            ),
            with_reviewer=with_reviewer,
            model=model,
        )

    def _produce(
        self, item: Skill, task: _Task, *, with_reviewer: bool, model: str
    ) -> ComposeResult:
        current = task.current
        changed = self._ask_draft(task.prompt, model)
        rounds = 1
        open_points: tuple[str, ...] = ()
        while with_reviewer:
            merged = {**current, **changed}
            review = self._ask_review(item, merged, task.context, model)
            open_points = () if review.approved else review.points
            if review.approved or rounds == MAX_REVIEW_ROUNDS:
                break
            revision = prompts.revise_prompt(
                item.name, item.recipe, merged, review.points, "Reviewer points"
            )
            changed = {**changed, **self._ask_draft(revision, model)}
            rounds += 1
        if "SKILL.md" not in {**current, **changed}:
            raise ToolError(f"{item.name}: the agent returned no SKILL.md")
        created = tuple(sorted(name for name in changed if not (item.path / name).exists()))
        # Writes only now, so a failed agent call or a bad path leaves the draft untouched.
        store.write_draft(item.path, changed)
        return ComposeResult(item.name, tuple(sorted(changed)), created, rounds, open_points)

    def _ask_draft(self, prompt: str, model: str) -> dict[str, str]:
        reply = self._runner.run(prompt, model)
        files = _parse_json(reply).get("files")
        # An empty map is a valid answer: the draft already covers the change.
        if not isinstance(files, dict):
            raise ToolError(f"agent reply has no files: {reply[:300]!r}")
        table = cast("dict[str, object]", files)
        result: dict[str, str] = {}
        for name, text in table.items():
            if not isinstance(text, str):
                raise ToolError(f"agent reply: content of {name} is not text")
            result[name] = text
        return result

    def _ask_review(self, item: Skill, draft: dict[str, str], context: str, model: str) -> _Review:
        prompt = prompts.review_prompt(item.name, item.recipe, draft, context)
        reply = _parse_json(self._runner.run(prompt, model))
        approved = reply.get("approved")
        points = reply.get("points", [])
        if not isinstance(approved, bool) or not isinstance(points, list):
            raise ToolError(f"agent reply is not a review: {reply}")
        return _Review(approved, tuple(str(point) for point in cast("list[object]", points)))

    def _judge_skill(self, item: Skill, model: str) -> list[Judgement]:
        return [
            self._judge(item, status, model)
            for status in self._source_statuses(item)
            if status.state != "current"
        ]

    def _judge(self, item: Skill, status: SourceStatus, model: str) -> Judgement:
        match status.state:
            case "gone":
                return Judgement(item.name, status, None, "source gone upstream", cached=False)
            case "unpinned":
                return Judgement(item.name, status, None, "no pin to compare, accept", cached=False)
            case "current" | "changed":
                pass
            case _:
                _never: Never = status.state
        draft = store.read_draft(item.path)
        diff = self._diff_text(item, status)
        prompt = prompts.eval_prompt(item.name, item.recipe, draft, status.source, diff)
        cache = self._eval_cache(prompt)
        cached = cache.exists()
        reply = cache.read_text(encoding="utf-8") if cached else self._runner.run(prompt, model)
        verdict, reason = _parse_verdict(reply)
        if not cached:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(reply, encoding="utf-8")
        return Judgement(item.name, status, verdict, reason, cached=cached)

    def _eval_cache(self, prompt: str) -> Path:
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        return self._settings.cache_dir / "eval" / f"{digest}.json"

    def _diff_text(self, item: Skill, status: SourceStatus) -> str:
        source = status.source
        if source.tree_sha is None or status.upstream is None:
            raise ToolError(f"{source.repo}: {status.state} source has no diff")
        text = self._upstream.diff(source.repo, source.tree_sha, status.upstream)
        self._review_file(item, source).write_text(status.upstream, encoding="utf-8")
        return text

    def _source_text(self, item: Skill, source: Source) -> str:
        sha = source.tree_sha or self._upstream.tree_sha(source.repo, source.ref, source.path)
        if sha is None:
            raise ToolError(f"{item.name}: source gone upstream: {source.repo} {source.path}")
        if source.tree_sha is None:
            self._review_file(item, source).write_text(sha, encoding="utf-8")
        files = self._upstream.read_files(source.repo, sha, source.path)
        return prompts.source_block(source, files)

    def _reviewed(self, item: Skill, source: Source) -> str | None:
        path = self._review_file(item, source)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def _review_file(self, item: Skill, source: Source) -> Path:
        # Repo, ref and path are printable, so a newline cannot join two keys into one.
        key = "\n".join((str(item.path), source.repo, source.ref, source.path))
        folder = self._settings.cache_dir / "reviewed"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / hashlib.sha256(key.encode()).hexdigest()

    def _source_statuses(self, item: Skill) -> tuple[SourceStatus, ...]:
        statuses: list[SourceStatus] = []
        for source in item.recipe.sources:
            upstream = self._upstream.tree_sha(source.repo, source.ref, source.path)
            statuses.append(SourceStatus(source, upstream, source_state(source, upstream)))
        return tuple(statuses)

    def _adopt_fork(self, folder: Path) -> AdoptResult:
        if (folder / store.RECIPE_FILE).exists():
            raise ToolError(f"{folder.name}: already has a {store.RECIPE_FILE}")
        _reject_escaping_links(folder)
        source = _source_from_frontmatter(folder)
        return self._write_adopted(folder, source, None)

    def _adopt_installed(self, skill: str) -> AdoptResult:
        entry = self._lock_entry(skill)
        installed = self._settings.installed_skills / skill
        target = self._settings.custom_skills / PurePosixPath(skill).name
        if not installed.is_dir():
            raise ToolError(f"{skill}: in the lock file but not installed at {installed}")
        if target.exists():
            raise ToolError(f"{skill}: {target} already exists")
        _reject_escaping_links(installed)
        try:
            source = Source(
                repo=_github_repo(entry["sourceUrl"], skill),
                ref="HEAD",
                path=_lock_folder(entry["skillPath"]),
                tree_sha=entry["skillFolderHash"],
                role="base",
            )
        except (KeyError, TypeError) as error:
            raise ToolError(f"{skill}: bad lock entry: {error!r}") from error
        try:
            shutil.copytree(installed, target, symlinks=True)
        except OSError as error:
            raise ToolError(f"{skill}: cannot copy {installed} to {target}: {error}") from error
        return self._write_adopted(target, source, f"npx skills remove --global {skill}")

    def _write_adopted(self, folder: Path, source: Source, removal: str | None) -> AdoptResult:
        path = folder.resolve()
        store.save_recipe(path, Recipe(brief="", feedback=(), sources=(source,)))
        store.add_to_catalog(self._settings.catalog, path)
        return AdoptResult(path.name, path, (source,), removal)

    def _lock_entry(self, skill: str) -> dict[str, str]:
        lock = self._settings.skill_lock
        try:
            skills = json.loads(lock.read_text(encoding="utf-8"))["skills"]
            return skills[skill]
        except FileNotFoundError as error:
            raise ToolError(f"{skill}: no such folder, and no lock file at {lock}") from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ToolError(f"cannot read lock file {lock}: {error}") from error
        except KeyError as error:
            raise ToolError(
                f"{skill}: not a folder in {self._settings.custom_skills} and not in {lock}"
            ) from error

    def _each[T](self, skill: str | None, work: Callable[[Skill], list[T]]) -> Batch[T]:
        if skill is not None:
            return Batch(tuple(work(self._resolve(skill))), ())
        results: list[T] = []
        errors: list[str] = []
        # A deleted folder or an unreachable repo must not stop the other skills in the catalog.
        for path in store.load_catalog(self._settings.catalog).skills:
            try:
                results += work(Skill(path, store.load_recipe(path)))
            except ToolError as error:
                errors.append(f"{path.name}: {error}")
        return Batch(tuple(results), tuple(errors))

    def _resolve(self, skill: str) -> Skill:
        path = Path(skill).expanduser()
        catalog = store.load_catalog(self._settings.catalog).skills
        if (path / store.RECIPE_FILE).is_file():
            # A recipe picks what git clones and what the prompt obeys, and a cloned skill can ship
            # its own. Only a folder the user put in the catalog is trusted.
            recipe = store.load_recipe(path)
            if path.resolve() not in {entry.resolve() for entry in catalog}:
                raise ToolError(
                    f"{path.resolve()}: not in the catalog, so its {store.RECIPE_FILE} is not "
                    f"trusted. It clones {repos_of(recipe)}. Check them, then rerun with "
                    "--trust-recipe"
                )
            return Skill(path.resolve(), recipe)
        for entry in catalog:
            if entry.name == skill:
                return Skill(entry, store.load_recipe(entry))
        raise ToolError(f"{skill}: no {store.RECIPE_FILE} there and not in the catalog")

    def _model(self, flag: str | None) -> str:
        return flag or store.load_catalog(self._settings.catalog).model or DEFAULT_MODEL


def repos_of(recipe: Recipe) -> str:
    return ", ".join(sorted({source.repo for source in recipe.sources})) or "nothing"


def _reject_escaping_links(folder: Path) -> None:
    links = store.escaping_links(folder)
    if links:
        raise ToolError(f"{folder.name}: links that leave the skill folder: {links}")


def _github_repo(value: str, skill: str) -> str:
    # Frontmatter and lock files are third-party text, so they cannot name a local or ssh clone.
    # Only a recipe written by hand can.
    if OWNER_REPO.fullmatch(value) or GITHUB_URL.fullmatch(value.removesuffix(DOT_GIT)):
        return value
    raise ToolError(f"{skill}: source must be owner/repo or a github.com URL, got {value!r}")


def _source_from_frontmatter(folder: Path) -> Source:
    skill_file = folder / "SKILL.md"
    if not skill_file.is_file():
        raise ToolError(f"{folder.name}: no SKILL.md")
    try:
        text = skill_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ToolError(f"{folder.name}: cannot read {skill_file}: {error}") from error
    header = FRONTMATTER.match(text)
    keys = dict(FORK_KEYS.findall(header.group(1))) if header else {}
    if "forked-from" in keys and "fork-base-tree" in keys:
        url = FORK_URL.fullmatch(keys["forked-from"])
        if url is None:
            raise ToolError(f"{folder.name}: forked-from is not a GitHub tree URL")
        owner, repo, ref, path = url.groups()
        return Source(
            repo=_github_repo(f"https://github.com/{owner}/{repo}.git", folder.name),
            ref=ref,
            path=path,
            tree_sha=keys["fork-base-tree"],
            role="base",
        )
    needed = ("github-repo", "github-ref", "github-tree-sha", "github-path")
    if all(key in keys for key in needed):
        return Source(
            repo=_github_repo(keys["github-repo"], folder.name),
            ref=keys["github-ref"],
            path=keys["github-path"],
            tree_sha=keys["github-tree-sha"],
            role="base",
        )
    raise ToolError(
        f"{folder.name}: no forked-from or gh skill keys in its frontmatter, "
        f"write {store.RECIPE_FILE} by hand"
    )


def _parse_json(text: str) -> dict[str, object]:
    fence = JSON_FENCE.search(text)
    body = fence.group(1) if fence else text[text.find("{") : text.rfind("}") + 1]
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as error:
        raise ToolError(f"agent reply is not JSON: {error}: {text[:200]!r}") from error
    if not isinstance(parsed, dict):
        raise ToolError(f"agent reply is not a JSON object: {text[:200]!r}")
    return cast("dict[str, object]", parsed)


def _parse_verdict(text: str) -> tuple[Verdict, str]:
    reply = _parse_json(text)
    verdict = reply.get("verdict")
    for known in VERDICTS:
        if verdict == known:
            return known, str(reply.get("reason", ""))
    raise ToolError(f"agent reply has no valid verdict: {text[:200]!r}")


def _lock_folder(skill_path: str) -> str:
    # A skill at the repo root has skillPath "SKILL.md", whose parent is ".".
    parent = str(PurePosixPath(skill_path).parent)
    return "" if parent == "." else parent
