"""Deterministic checks for mechanical project rules documented in AGENTS.md.

Run with `uv run python scripts/check_rules.py` (also wired into the pre-commit hook).
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
UI_DIR = SRC / "wordy" / "app"
HEAVY_MODULES = ("torch", "transformers", "pyannote")

HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
FONT_NAME_RE = re.compile(
    r"\b(?:Georgia|Arial|Helvetica|Courier|Times New Roman|DM Sans|DMSans|"
    r"Newsreader|DM Serif Display)\b"
)
ASSET_EXT_RE = re.compile(r"\.(?:png|svg|ttf|otf|icns|ico)\b", re.IGNORECASE)

BACKTICK_RE = re.compile(r"`([^`\n]+)`")
PATH_EXT_RE = re.compile(r"^[\w.-]+\.(?:py|md|toml|yml|yaml|spec|lock|txt)$")
LINE_REF_RE = re.compile(r"^([\w./-]+\.py):.*$")

# Local-only paths that are intentionally gitignored and may not exist in a fresh clone.
LOCAL_ONLY_NAMES = {"STYLE.md", "design.md"}
LOCAL_ONLY_PREFIXES = (
    "sample/",
    "brand/",
    "build/",
    "dist/",
    ".venv/",
    "models/whisper-base/",
    "models/pyannote-speaker-diarization-community-1/",
)
IGNORED_DIRS = {
    ".git",
    ".venv",
    ".ruff_cache",
    ".pytest_cache",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "sample",
    "brand",
}


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.body and isinstance(node.body[0], ast.Expr):
            value = node.body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                ids.add(id(value))
    return ids


def check_theme_literals() -> list[str]:
    violations: list[str] = []
    for path in sorted(UI_DIR.glob("*.py")):
        if path.name == "theme.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        docstrings = _docstring_nodes(tree)
        rel = path.relative_to(ROOT)
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
            ):
                continue
            for label, pattern in (
                ("hardcoded colour", HEX_COLOR_RE),
                ("hardcoded font family", FONT_NAME_RE),
                ("hardcoded asset filename", ASSET_EXT_RE),
            ):
                if pattern.search(node.value):
                    violations.append(
                        f"{rel}:{node.lineno}: {label} {node.value!r}; consume theme.py instead"
                    )
    return violations


def check_config_cycle() -> list[str]:
    path = SRC / "wordy" / "config.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "wordy" or alias.name.startswith("wordy."):
                    violations.append(
                        f"{path.relative_to(ROOT)}:{node.lineno}: config.py must not import "
                        f"{alias.name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "wordy" or module.startswith("wordy."):
                violations.append(
                    f"{path.relative_to(ROOT)}:{node.lineno}: config.py must not import {module}"
                )
    return violations


def _module_level_imports(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Import):
                for alias in child.names:
                    found.append((child.lineno, alias.name))
            elif isinstance(child, ast.ImportFrom):
                module = child.module or ""
                found.append((child.lineno, module))
            else:
                walk(child)

    walk(tree)
    return found


def check_lazy_heavy_imports() -> list[str]:
    violations: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(ROOT)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        is_ui = UI_DIR in path.parents or path == SRC / "wordy" / "main.py"
        for lineno, module in _module_level_imports(tree):
            root = module.split(".", 1)[0]
            if path.name != "transcribe.py" and root in HEAVY_MODULES:
                violations.append(
                    f"{rel}:{lineno}: import {module} lazily from the worker, not at module level"
                )
            if is_ui and (module == "wordy.transcribe" or module.startswith("wordy.transcribe.")):
                violations.append(
                    f"{rel}:{lineno}: UI modules must import wordy.transcribe inside the worker"
                )
    return violations


def _repo_basenames() -> set[str]:
    names: set[str] = set()
    for path in ROOT.rglob("*"):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        if path.is_file():
            names.add(path.name)
    return names


def _ignored_path_token(token: str) -> bool:
    if token in LOCAL_ONLY_NAMES or token.startswith(LOCAL_ONLY_PREFIXES):
        return True
    if any(ch in token for ch in " *<>?{}()=\"'~$|"):
        return True
    if "://" in token or "..." in token or token.startswith(("/", "-")):
        return True
    return token.split("/", 1)[0] in {"platformdirs", "sys", "os", "wordy"}


def check_doc_paths() -> list[str]:
    violations: list[str] = []
    docs = [ROOT / "AGENTS.md", *sorted((ROOT / "docs").glob("*.md"))]
    basenames = _repo_basenames()
    for doc in docs:
        if not doc.exists():
            continue
        text = doc.read_text(encoding="utf-8")
        for match in BACKTICK_RE.finditer(text):
            raw = match.group(1).strip()
            line_no = text.count("\n", 0, match.start()) + 1
            ref = LINE_REF_RE.match(raw)
            token = ref.group(1) if ref else raw
            if _ignored_path_token(token):
                continue
            if "/" in token:
                candidate = token.rstrip("/")
                if not (ROOT / candidate).exists():
                    violations.append(
                        f"{doc.relative_to(ROOT)}:{line_no}: path `{raw}` does not exist"
                    )
            elif PATH_EXT_RE.match(token) and token not in basenames:
                violations.append(f"{doc.relative_to(ROOT)}:{line_no}: file `{raw}` does not exist")
    return violations


def main() -> int:
    checks = (
        check_theme_literals,
        check_config_cycle,
        check_lazy_heavy_imports,
        check_doc_paths,
    )
    violations: list[str] = []
    for check in checks:
        violations.extend(check())
    if violations:
        print(f"{len(violations)} rule violation(s):")
        for violation in violations:
            print(f"  {violation}")
        return 1
    print("All rule checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
