#!/usr/bin/env python3
"""The product is called Kokpit where people read its name. The code it comes from says "Harness" for itself, so a merge
brings the old name back:

    python scripts/product_name.py          the lines that still say it (exit code 1 when there are some)
    python scripts/product_name.py --fix    writes "Kokpit" there

Proper names stay (Harness Maxxing, Harness Link, DeepSeek Harness), and so do comments, docstrings and the lines of ALLOWED.
"""
from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WHERE = ("server/maxxing", "core/src/translate.rs", "templates", "skills", "docs/user", "web/mock/server.mjs",
         "android/app/src/main/res")
SUFFIXES = {".py", ".md", ".js", ".mjs", ".json", ".rs", ".toml", ".xml"}
NAME = re.compile(r"(?<!DeepSeek )(?<!Agent )(?<!-)\bHarness\b(?!-| (?:Maxxing|Link|topic)\b|%20)")
ALLOWED = {
    "server/maxxing/local_models.py": "the source of the built-in voices, an identifier the page compares",
    "server/maxxing/codediff.py": "the author of the photos of a repository, never shown",
    "server/maxxing/packs.py": "the topic system/harness, by its name",
    "docs/user/01-welcome.md": "the word itself, in the glossary",
}


def _spans(path: Path, text: str) -> list[tuple[int, int, int]]:
    """(line, first column, last column) of each text of the file: string literals in Python, whole lines elsewhere."""
    if path.suffix != ".py":
        return [(n, 0, len(ln)) for n, ln in enumerate(text.splitlines(keepends=True), 1)]
    notes = {node.body[0].value.lineno for node in ast.walk(ast.parse(text))
             if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body
             and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    lines, kinds, out = text.splitlines(keepends=True), {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)}, []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type in kinds and tok.start[0] not in notes:
            for n in range(tok.start[0], tok.end[0] + 1):
                out.append((n, tok.start[1] if n == tok.start[0] else 0,
                            tok.end[1] if n == tok.end[0] else len(lines[n - 1])))
    return out


def check(fix: bool = False) -> list[str]:
    found = []
    files = [f for w in WHERE for f in ([ROOT / w] if (ROOT / w).is_file() else sorted((ROOT / w).rglob("*")))]
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if path.suffix not in SUFFIXES or not path.is_file() or rel in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8")
        if not NAME.search(text):
            continue
        lines = text.splitlines(keepends=True)
        for n, first, last in reversed(_spans(path, text)):      # from the end: the columns before stay right
            old = lines[n - 1]
            new = old[:first] + NAME.sub("Kokpit", old[first:last]) + old[last:]
            if new != old:
                found.append(f"{rel}:{n}: {old.strip()[:160]}")
                lines[n - 1] = new
        if fix and "".join(lines) != text:
            path.write_text("".join(lines), encoding="utf-8", newline="\n")
    return found


if __name__ == "__main__":
    left = check("--fix" in sys.argv[1:])
    print("\n".join(left) or "nothing")
    raise SystemExit(1 if left and "--fix" not in sys.argv[1:] else 0)
