import json
import re
import tomllib
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from skill_compose.domain import Recipe, Source, ToolError

RECIPE_FILE = "compose.toml"
RESERVED_NAMES = frozenset({RECIPE_FILE, ".git"})
# A FAT or NTFS short name such as GIT~1 opens the long name it stands for, .git included.
SHORT_NAME = re.compile(r"~\d")


@dataclass(frozen=True)
class Catalog:
    model: str | None = None
    skills: tuple[Path, ...] = ()


def load_recipe(skill_path: Path) -> Recipe:
    path = skill_path / RECIPE_FILE
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return Recipe(
            brief=_text(data.get("brief", "")),
            feedback=tuple(_text(note) for note in _items(data.get("feedback", []))),
            sources=tuple(_parse_source(item) for item in _items(data["source"])),
        )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError, TypeError) as error:
        raise ToolError(f"cannot read recipe {path}: {error}") from error


def save_recipe(skill_path: Path, recipe: Recipe) -> None:
    lines = [f"brief = {_toml(recipe.brief)}", f"feedback = {_toml_list(recipe.feedback)}"]
    for source in recipe.sources:
        lines += [
            "",
            "[[source]]",
            f"repo = {_toml(source.repo)}",
            f"ref = {_toml(source.ref)}",
            f"path = {_toml(source.path)}",
        ]
        if source.tree_sha is not None:
            lines.append(f"tree-sha = {_toml(source.tree_sha)}")
        lines.append(f"role = {_toml(source.role)}")
    (skill_path / RECIPE_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_catalog(path: Path) -> Catalog:
    if not path.exists():
        return Catalog()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        model = data.get("model")
        return Catalog(
            model=None if model is None else _text(model),
            skills=tuple(Path(_text(item)).expanduser() for item in _items(data.get("skills", []))),
        )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, TypeError) as error:
        raise ToolError(f"cannot read catalog {path}: {error}") from error


def add_to_catalog(path: Path, skill_path: Path) -> None:
    if skill_path.resolve() in {entry.resolve() for entry in load_catalog(path).skills}:
        return
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    edited = _with_skill(text, _home_spelling(skill_path))
    if edited is None:
        raise ToolError(f"cannot add {skill_path} to catalog {path}: add it to skills by hand")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(edited, encoding="utf-8")


def read_draft(skill_path: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(skill_path.rglob("*")):
        relative = path.relative_to(skill_path)
        # A link could pull any local file into a prompt, so links never reach the agent. Dot paths
        # hold local state (.env, .venv) that must not leave the machine either.
        if (
            path.is_symlink()
            or not path.is_file()
            or _is_hidden(relative.parts)
            or _is_reserved(relative.parts)
        ):
            continue
        try:
            files[relative.as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            # A binary asset cannot go into a text prompt, and the agent never writes one.
            continue
    return files


def write_draft(skill_path: Path, files: dict[str, str]) -> None:
    root = skill_path.resolve()
    targets = {name: _safe_target(root, name) for name in files}
    folders = {parent for target in targets.values() for parent in target.parents}
    # Checked before the first write, so a bad name leaves the draft as it was.
    for name, target in targets.items():
        if target in folders or target.is_dir() or _under_a_file(target):
            raise ToolError(
                f"agent returned a file name that is a folder or under a file: {name!r}"
            )
    for name, target in targets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(files[name], encoding="utf-8")


def escaping_links(skill_path: Path) -> list[str]:
    root = skill_path.resolve()
    return sorted(
        path.relative_to(skill_path).as_posix()
        for path in skill_path.rglob("*")
        if path.is_symlink() and not path.resolve().is_relative_to(root)
    )


def _safe_target(root: Path, name: str) -> Path:
    # A control character can rewrite the terminal line that reports the write.
    if not name.isprintable():
        raise ToolError(f"agent returned a file name with control characters: {name!r}")
    target = (root / name).resolve()
    relative_parts = target.relative_to(root).parts if target.is_relative_to(root) else None
    # A dot path (.gitignore, .envrc, .venv) can hide files from git status or run on its own,
    # and the agent never sees one, so it has no reason to write one.
    if (
        relative_parts is None
        or _is_hidden(relative_parts)
        or _is_reserved(relative_parts)
        or any(SHORT_NAME.search(part) for part in relative_parts)
    ):
        raise ToolError(f"agent returned a file outside the draft: {name!r}")
    return target


def _under_a_file(target: Path) -> bool:
    return any(parent.exists() and not parent.is_dir() for parent in target.parents)


def _with_skill(text: str, entry: str) -> str | None:
    # Inserts into the text rather than rewriting it, so comments, unknown keys and ~ paths stay as
    # written. Only an insert that parses to the old catalog plus the entry is kept.
    data = tomllib.loads(text)
    item = _toml(entry)
    if "skills" not in data:
        return f"skills = [\n    {item},\n]\n{text}"
    expected: dict[str, object] = {**data, "skills": [*_items(data["skills"]), entry]}
    for end in (index for index, char in enumerate(text) if char == "]"):
        line = text.rfind("\n", 0, end) + 1
        candidates = [(end, f", {item}"), (end, item)]
        if not text[line:end].strip():
            candidates.insert(0, (line, f"    {item},\n"))
        for at, insert in candidates:
            edited = text[:at] + insert + text[at:]
            if _parses_to(edited, expected):
                return edited
    return None


def _parses_to(text: str, expected: dict[str, object]) -> bool:
    try:
        return tomllib.loads(text) == expected
    except tomllib.TOMLDecodeError:
        return False


def _home_spelling(path: Path) -> str:
    # A catalog kept in a dotfiles repo must work on a machine with another home folder.
    home = Path.home().resolve()
    return str(Path("~") / path.relative_to(home)) if path.is_relative_to(home) else str(path)


def _is_hidden(parts: tuple[str, ...]) -> bool:
    return any(part.startswith(".") for part in parts)


def _is_reserved(parts: tuple[str, ...]) -> bool:
    # macOS file systems ignore case and treat Unicode forms alike, so COMPOSE.TOML is compose.toml.
    return any(unicodedata.normalize("NFC", part).casefold() in RESERVED_NAMES for part in parts)


def _parse_source(item: object) -> Source:
    if not isinstance(item, dict):
        raise TypeError("each [[source]] must be a table")
    table = cast("dict[str, object]", item)
    sha = table.get("tree-sha")
    return Source(
        repo=_text(table["repo"]),
        ref=_text(table["ref"]),
        path=_text(table["path"]),
        tree_sha=None if sha is None else _text(sha) or None,
        role=_text(table.get("role", "")),
    )


def _items(value: object) -> list[object]:
    if not isinstance(value, list):
        raise TypeError(f"expected a list, got {value!r}")
    return cast("list[object]", value)


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected a string, got {value!r}")
    return value


def _toml(value: str) -> str:
    # shortcut: long multi-line briefs stay on one line, use triple quotes if hand-editing hurts.
    # A JSON string is a valid TOML basic string, except for a raw DEL.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _toml_list(values: Iterable[str]) -> str:
    items = [_toml(value) for value in values]
    if not items:
        return "[]"
    body = "".join(f"    {item},\n" for item in items)
    return f"[\n{body}]"
