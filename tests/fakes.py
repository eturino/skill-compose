from pathlib import Path

from skill_compose.domain import ToolError
from skill_compose.settings import Settings

OLD = "a" * 40
NEW = "b" * 40
SAME = "c" * 40


class FakeUpstream:
    def __init__(self) -> None:
        self.trees: dict[tuple[str, str, str], str] = {}
        self.diffs: dict[tuple[str, str, str], str] = {}
        self.files: dict[str, dict[str, str]] = {}
        self.unreachable: set[str] = set()

    def tree_sha(self, repo: str, ref: str, path: str) -> str | None:
        if repo in self.unreachable:
            raise ToolError(f"git clone {repo} failed: repository not found")
        return self.trees.get((repo, ref, path))

    def diff(self, repo: str, old: str, new: str) -> str:
        return self.diffs[(repo, old, new)]

    def read_files(self, repo: str, sha: str, path: str) -> dict[str, str]:
        return self.files[sha]


class ScriptedRunner:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.models: list[str] = []

    def run(self, prompt: str, model: str) -> str:
        self.prompts.append(prompt)
        self.models.append(model)
        if not self.replies:
            raise ToolError("scripted runner has no reply left")
        return self.replies.pop(0)


def make_settings(root: Path) -> Settings:
    return Settings(agents_home=root / "agents", cache_dir=root / "cache")
