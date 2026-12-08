"""Tidy must never permanently delete user files. This test reads every Tidy module and fails
if it reaches for a delete API, CacheFlow's cleaner, or the Recycle-Bin emptier.

The few allowed removals are listed explicitly with the one function each may appear in.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

TIDY = Path(__file__).resolve().parent.parent / "tidy"

FORBIDDEN_MODULES = {"core.cleaner", "core.storage", "send2trash"}
FORBIDDEN_ATTRS = {"unlink", "rmtree", "removedirs", "empty_recycle_bin", "SHEmptyRecycleBinW", "DeleteFileW", "truncate"}
# call name -> functions allowed to use it
ALLOWED = {
    "remove": {"discard_own_temp", "forget_index_file"},
    "rmdir": {"remove_empty_dir"},
}


class _Visitor(ast.NodeVisitor):
    def __init__(self, filename: str) -> None:
        self.filename = filename
        self.func_stack: list[str] = []
        self.problems: list[str] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.func_stack.append(node.name)
        self.generic_visit(node)
        self.func_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def _where(self, node: ast.AST) -> str:
        return f"{self.filename}:{getattr(node, 'lineno', '?')}"

    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            if a.name in FORBIDDEN_MODULES:
                self.problems.append(f"{self._where(node)} imports {a.name}")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        mod = node.module or ""
        if mod in FORBIDDEN_MODULES:
            self.problems.append(f"{self._where(node)} imports from {mod}")
        for a in node.names:
            if a.name in FORBIDDEN_ATTRS or a.name in ALLOWED:
                self.problems.append(f"{self._where(node)} imports {a.name}")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in FORBIDDEN_ATTRS:
            self.problems.append(f"{self._where(node)} uses .{node.attr}")
        if node.attr in ALLOWED:
            fn = self.func_stack[-1] if self.func_stack else "<module>"
            if fn not in ALLOWED[node.attr]:
                self.problems.append(f"{self._where(node)} uses .{node.attr} inside {fn}()")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        # open(..., "w"/"a"/"r+") on arbitrary paths could truncate user files; only "xb" and
        # read modes are used (write_bytes is limited to the test Recycle Bin's own index files).
        if isinstance(node.func, ast.Name) and node.func.id == "open" and len(node.args) >= 2:
            mode = node.args[1]
            if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
                if any(c in mode.value for c in "wa+"):
                    self.problems.append(f"{self._where(node)} opens a file with mode {mode.value!r}")
        self.generic_visit(node)


class TidyNeverDeletesTests(unittest.TestCase):
    def test_no_delete_apis_in_tidy(self) -> None:
        files = sorted(TIDY.glob("*.py"))
        self.assertTrue(files, "tidy package not found")
        problems: list[str] = []
        for f in files:
            v = _Visitor(f.name)
            v.visit(ast.parse(f.read_text(encoding="utf-8"), filename=str(f)))
            problems += v.problems
        self.assertEqual(problems, [], "Tidy must not permanently delete anything:\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
