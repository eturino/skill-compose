import ast
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "skill_compose"


def imports_of(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_subprocess_is_imported_only_in_repositories() -> None:
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if "subprocess" in imports_of(path) and path.parent.name != "repositories"
    ]

    assert offenders == []


def test_the_domain_imports_nothing_from_the_app() -> None:
    assert [n for n in imports_of(SRC / "domain.py") if n.startswith("skill_compose")] == []
