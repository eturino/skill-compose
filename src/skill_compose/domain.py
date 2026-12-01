import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

SourceState = Literal["current", "changed", "gone", "unpinned"]
Verdict = Literal["adopt", "skip", "partial"]

TREE_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
OWNER_REPO = re.compile(r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*")
GITHUB_URL = re.compile(r"https://github\.com/[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*")


class ToolError(Exception):
    pass


@dataclass(frozen=True)
class Source:
    repo: str
    ref: str
    path: str
    tree_sha: str | None
    role: str

    def __post_init__(self) -> None:
        # Every recipe, frontmatter and lock value passes here, and each one reaches a git argv.
        if self.tree_sha is not None and not TREE_SHA.fullmatch(self.tree_sha):
            raise ToolError(f"not a git object hash: {self.tree_sha!r}")
        for value in (self.ref, self.path):
            if value.startswith("-"):
                raise ToolError(f"a ref or path cannot start with a dash: {value!r}")
        # These values are printed for the user to check before trusting a recipe, so a terminal
        # escape could fake what they read.
        for value in (self.repo, self.ref, self.path):
            if not value.isprintable():
                raise ToolError(f"a repo, ref or path has control characters: {value!r}")


@dataclass(frozen=True)
class Recipe:
    brief: str
    feedback: tuple[str, ...]
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Skill:
    path: Path
    recipe: Recipe

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(frozen=True)
class SourceStatus:
    source: Source
    upstream: str | None
    state: SourceState


@dataclass(frozen=True)
class SkillStatus:
    name: str
    path: Path
    sources: tuple[SourceStatus, ...]


@dataclass(frozen=True)
class SourceDiff:
    skill: str
    status: SourceStatus
    text: str


@dataclass(frozen=True)
class Judgement:
    skill: str
    status: SourceStatus
    verdict: Verdict | None
    reason: str
    cached: bool


@dataclass(frozen=True)
class ComposeResult:
    skill: str
    written: tuple[str, ...]
    created: tuple[str, ...]
    rounds: int
    open_points: tuple[str, ...]


@dataclass(frozen=True)
class Batch[T]:
    """Results of a run over one skill or the catalog, and one error line per skill that failed."""

    results: tuple[T, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True)
class AdoptResult:
    skill: str
    path: Path
    sources: tuple[Source, ...]
    removal_command: str | None


class Upstream(Protocol):
    def tree_sha(self, repo: str, ref: str, path: str) -> str | None: ...

    def diff(self, repo: str, old: str, new: str) -> str: ...

    def read_files(self, repo: str, sha: str, path: str) -> dict[str, str]: ...


class Runner(Protocol):
    def run(self, prompt: str, model: str) -> str: ...


def source_state(source: Source, upstream: str | None) -> SourceState:
    if upstream is None:
        return "gone"
    if source.tree_sha is None:
        return "unpinned"
    return "current" if source.tree_sha == upstream else "changed"
