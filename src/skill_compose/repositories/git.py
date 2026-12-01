import hashlib
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from skill_compose.domain import OWNER_REPO, ToolError

TIMEOUT_SECONDS = 300
FETCH_REFSPECS = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
REV_PARSE_NOT_FOUND = 1
# `git rev-parse --local-env-vars`: set inside a git hook, they would point every cache command at
# the caller's repo.
CALLER_REPO_VARS = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_OBJECT_DIRECTORY",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_IMPLICIT_WORK_TREE",
        "GIT_GRAFT_FILE",
        "GIT_INDEX_FILE",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_REPLACE_REF_BASE",
        "GIT_PREFIX",
        "GIT_SHALLOW_FILE",
        "GIT_COMMON_DIR",
    }
)


class GitUpstream:
    def __init__(self, cache_dir: Path) -> None:
        self._repos_dir = cache_dir / "repos"
        self._fetched: set[str] = set()

    def tree_sha(self, repo: str, ref: str, path: str) -> str | None:
        result = _run(
            ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}:{path}"],
            self._refresh(repo),
        )
        if result.returncode == REV_PARSE_NOT_FOUND:
            return None
        return _checked(result).decode().strip()

    def diff(self, repo: str, old: str, new: str) -> str:
        args = ["diff", "--no-color", "--no-ext-diff", "--end-of-options", old, new]
        return _checked(_run(args, self._refresh(repo))).decode(errors="replace")

    def read_files(self, repo: str, sha: str, path: str) -> dict[str, str]:
        clone = self._refresh(repo)
        if _git(["cat-file", "-t", "--end-of-options", sha], clone).decode().strip() == "blob":
            names = [PurePosixPath(path).name]
            blobs = {names[0]: sha}
        else:
            names = (
                _git(["ls-tree", "-r", "-z", "--name-only", "--end-of-options", sha], clone)
                .decode()
                .split("\0")
            )
            blobs = {name: f"{sha}:{name}" for name in names if name}
        files: dict[str, str] = {}
        for name, blob in blobs.items():
            content = _git(["cat-file", "--end-of-options", "blob", blob], clone)
            try:
                files[name] = content.decode()
            except UnicodeDecodeError:
                # A binary asset cannot go into a text prompt, and the agent never writes one.
                continue
        return files

    def _refresh(self, repo: str) -> Path:
        digest = hashlib.sha256(repo.encode()).hexdigest()[:16]
        clone = self._repos_dir / digest
        if repo in self._fetched:
            return clone
        if clone.exists():
            _git(["fetch", "--prune", "origin", *FETCH_REFSPECS], clone)
        else:
            self._repos_dir.mkdir(parents=True, exist_ok=True)
            partial = clone.with_suffix(".partial")
            # A clone killed by the timeout cannot clean up after itself.
            shutil.rmtree(partial, ignore_errors=True)
            _git(["clone", "--quiet", "--bare", "--", _clone_url(repo), str(partial)], None)
            partial.rename(clone)
        self._fetched.add(repo)
        return clone


def _clone_url(repo: str) -> str:
    return f"https://github.com/{repo}.git" if OWNER_REPO.fullmatch(repo) else repo


def _git(args: list[str], cwd: Path | None) -> bytes:
    return _checked(_run(args, cwd))


def _checked(result: subprocess.CompletedProcess[bytes]) -> bytes:
    if result.returncode != 0:
        command = " ".join(str(arg) for arg in result.args)
        raise ToolError(f"{command} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def _run(args: list[str], cwd: Path | None) -> subprocess.CompletedProcess[bytes]:
    env = {
        **{k: v for k, v in os.environ.items() if k not in CALLER_REPO_VARS},
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https:ssh:file",
    }
    try:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as error:
        raise ToolError(f"git {' '.join(args)} failed: {error}") from error
