"""D02 safety boundary: paper lifecycle must remain dependency-free and offline."""
import ast
from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "scripts" / "d02_paper_lifecycle.py"


class PaperOnlyBoundaryTests(unittest.TestCase):
    def test_paper_lifecycle_has_no_external_io_imports_or_calls(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
        allowed_imports = {"dataclasses", "enum"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed_imports)
            elif isinstance(node, ast.ImportFrom):
                self.assertIn((node.module or "").split(".")[0], allowed_imports)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(
                    node.func.id,
                    {"eval", "exec", "open", "__import__", "compile", "getattr"},
                )

    def test_paper_book_exposes_no_order_submission_method(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
        book = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "PaperBook"
        )
        self.assertEqual(
            {node.name for node in book.body if isinstance(node, ast.FunctionDef)},
            {"__init__", "retry_lookup", "create"},
        )


if __name__ == "__main__":
    unittest.main()
