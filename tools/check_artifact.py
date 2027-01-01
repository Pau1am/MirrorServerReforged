"""Self-check script for built MirrorServerReforged `.mcdr` artifacts.

Verifies whitelist membership (no README/CHANGELOG/docs), LF line endings,
zero `#` comments and docstrings in packaged `.py` files with preserved line
counts, valid syntax, valid metadata JSON, and clean `zipimport`.
"""

import ast
import io
import json
import os
import sys
import tokenize
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_MEMBERS = sorted([
    "mcdreforged.plugin.json",
    "requirements.txt",
    "mirror_server_reforged/__init__.py",
    "mirror_server_reforged/utils.py",
])


def check_artifact(artifact_path):
    assert os.path.isfile(artifact_path), "Artifact not found: {}".format(artifact_path)
    with zipfile.ZipFile(artifact_path, "r") as zf:
        names = sorted(zf.namelist())
        assert names == EXPECTED_MEMBERS, "Unexpected members: {} != {}".format(names, EXPECTED_MEMBERS)

        meta = json.loads(zf.read("mcdreforged.plugin.json").decode("utf-8"))
        expected_name = "MirrorServerReforged-v{}.mcdr".format(meta["version"])
        assert os.path.basename(artifact_path) == expected_name, (
            "Filename mismatch: {} != {}".format(os.path.basename(artifact_path), expected_name)
        )

        for name in names:
            raw_bytes = zf.read(name)
            assert b"\r\n" not in raw_bytes, "CRLF detected in {}".format(name)
            if name.endswith(".py"):
                text = raw_bytes.decode("utf-8")
                src_path = os.path.join(REPO_ROOT, *name.split("/"))
                with open(src_path, "r", encoding="utf-8") as sf:
                    src_lines = sf.read().replace("\r\n", "\n").splitlines()
                assert len(text.splitlines()) == len(src_lines), "Line count mismatch in {}".format(name)
                compile(text, name, "exec")
                for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                    assert tok.type != tokenize.COMMENT, "Comment left in {} line {}".format(name, tok.start[0])
                tree = ast.parse(text)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        assert ast.get_docstring(node) is None, "Docstring left in {} ({})".format(
                            name, getattr(node, "name", "<module>")
                        )

    # Verify zipimport from the built archive
    sys.path.insert(0, artifact_path)
    try:
        for mod in list(sys.modules):
            if mod == "mirror_server_reforged" or mod.startswith("mirror_server_reforged."):
                sys.modules.pop(mod, None)
        import mirror_server_reforged as m
        assert hasattr(m, "on_load") and hasattr(m, "on_info") and hasattr(m, "Status")
    finally:
        sys.path.remove(artifact_path)

    print("ARTIFACT CHECK PASSED:", artifact_path, "({} bytes)".format(os.path.getsize(artifact_path)))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target = sys.argv[1]
    else:
        with open(os.path.join(REPO_ROOT, "mcdreforged.plugin.json"), "r", encoding="utf-8") as f:
            ver = json.load(f)["version"]
        target = os.path.join(REPO_ROOT, "dist", "MirrorServerReforged-v{}.mcdr".format(ver))
    check_artifact(target)
