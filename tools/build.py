"""Whitelist packager for MirrorServerReforged.

Packages only runtime files (`mcdreforged.plugin.json`, `requirements.txt`, and
`mirror_server_reforged/*.py`) into `dist/MirrorServerReforged-v<version>.mcdr`.
Excludes README, CHANGELOG, and docs. Strips `#` comments and docstrings from
packaged `.py` files via `tokenize` + `ast` while preserving exact line numbers,
and normalizes all packaged text files to LF line endings.
"""

import ast
import io
import json
import os
import tokenize
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST_DIR = os.path.join(REPO_ROOT, "dist")
WHITELIST_FILES = [
    "mcdreforged.plugin.json",
    "requirements.txt",
    "mirror_server_reforged/__init__.py",
    "mirror_server_reforged/utils.py",
]


def _collect_docstring_ranges(source):
    tree = ast.parse(source)
    ranges = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.body:
                continue
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                ranges.append((first.lineno, first.col_offset, first.end_lineno, first.end_col_offset))
    return ranges


def strip_comments_and_docstrings(source):
    """Strip `#` comments and AST docstrings while preserving line numbers."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    doc_starts = {(start_line, start_col) for start_line, start_col, _, _ in _collect_docstring_ranges(source)}
    lines = source.splitlines(keepends=True)
    # Build mutable char grid per line for exact span clearing
    line_chars = [list(line) for line in lines]

    def blank_span(start_pos, end_pos, replace_with_pass=False):
        sl, sc = start_pos
        el, ec = end_pos
        for ln in range(sl, el + 1):
            chars = line_chars[ln - 1]
            c_start = sc if ln == sl else 0
            c_end = ec if ln == el else len(chars)
            for idx in range(c_start, min(c_end, len(chars))):
                if chars[idx] not in ("\n", "\r"):
                    chars[idx] = " "
        if replace_with_pass:
            chars = line_chars[sl - 1]
            for i, ch in enumerate("pass"):
                if sc + i < len(chars) and chars[sc + i] not in ("\n", "\r"):
                    chars[sc + i] = ch

    # Check if a docstring is the sole statement in its block (needs `pass`)
    tree = ast.parse(source)
    sole_doc_starts = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if len(node.body) == 1:
                first = node.body[0]
                if (
                    isinstance(first, ast.Expr)
                    and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)
                ):
                    sole_doc_starts.add((first.lineno, first.col_offset))

    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    for tok in tokens:
        if tok.type == tokenize.COMMENT:
            blank_span(tok.start, tok.end)
        elif tok.type == tokenize.STRING and tok.start in doc_starts:
            blank_span(tok.start, tok.end, replace_with_pass=tok.start in sole_doc_starts)

    cleaned_lines = []
    for chars in line_chars:
        text = "".join(chars)
        if text.endswith("\n"):
            cleaned_lines.append(text[:-1].rstrip(" \t") + "\n")
        else:
            cleaned_lines.append(text.rstrip(" \t"))
    result = "".join(cleaned_lines)
    # Verify exact line count & syntax
    assert len(result.splitlines()) == len(source.splitlines()), "Line count drift after stripping"
    compile(result, "<stripped>", "exec")
    return result


def build():
    meta_path = os.path.join(REPO_ROOT, "mcdreforged.plugin.json")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    version = meta["version"]
    os.makedirs(DIST_DIR, exist_ok=True)
    out_path = os.path.join(DIST_DIR, "MirrorServerReforged-v{}.mcdr".format(version))

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in WHITELIST_FILES:
            abs_path = os.path.join(REPO_ROOT, *rel.split("/"))
            with open(abs_path, "r", encoding="utf-8") as f:
                raw = f.read().replace("\r\n", "\n").replace("\r", "\n")
            if rel.endswith(".py"):
                raw = strip_comments_and_docstrings(raw)
            info = zipfile.ZipInfo(rel)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, raw.encode("utf-8"))

    print("Built:", out_path, "({} bytes)".format(os.path.getsize(out_path)))
    return out_path


if __name__ == "__main__":
    build()
