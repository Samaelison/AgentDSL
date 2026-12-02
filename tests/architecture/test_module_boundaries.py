from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

sys.path.insert(0, str(SRC))


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    return imports


class ModuleBoundaryTests(unittest.TestCase):
    def module_imports(self, module: str) -> set[str]:
        folder = SRC / "agentdsl" / module
        return {
            imported
            for path in folder.rglob("*.py")
            for imported in imported_modules(path)
        }

    def assert_no_prefixes(self, module: str, forbidden: tuple[str, ...]) -> None:
        violations = sorted(
            imported
            for imported in self.module_imports(module)
            if imported.startswith(forbidden)
        )
        self.assertEqual([], violations, f"{module} imports forbidden modules: {violations}")

    def test_required_module_packages_exist(self) -> None:
        required = {
            "approvals",
            "audit",
            "compiler",
            "connectors",
            "contracts",
            "conversations",
            "execution",
            "identity",
            "infrastructure",
            "leave_planning",
            "model_gateway",
            "planning",
            "policy",
            "registry",
            "scheduling",
        }
        present = {path.name for path in (SRC / "agentdsl").iterdir() if path.is_dir()}
        self.assertTrue(required <= present, sorted(required - present))

    def test_model_gateway_cannot_reach_execution_or_connectors(self) -> None:
        self.assert_no_prefixes(
            "model_gateway",
            ("agentdsl.connectors", "agentdsl.execution", "agentdsl.infrastructure"),
        )

    def test_planning_cannot_reach_execution_connectors_or_infrastructure(self) -> None:
        self.assert_no_prefixes(
            "planning",
            ("agentdsl.connectors", "agentdsl.execution", "agentdsl.infrastructure"),
        )

    def test_compiler_cannot_reach_connectors_or_provider_adapters(self) -> None:
        self.assert_no_prefixes(
            "compiler", ("agentdsl.connectors", "agentdsl.infrastructure")
        )

    def test_contracts_do_not_import_framework_or_provider_packages(self) -> None:
        self.assert_no_prefixes(
            "contracts",
            ("sqlalchemy", "fastapi", "httpx", "psycopg", "lmstudio", "agentdsl.infrastructure"),
        )

    def test_deterministic_modules_have_no_io_dependencies(self) -> None:
        forbidden = (
            "sqlalchemy",
            "fastapi",
            "httpx",
            "psycopg",
            "lmstudio",
            "requests",
            "socket",
            "agentdsl.infrastructure",
            "agentdsl.model_gateway",
            "agentdsl.connectors",
        )
        self.assert_no_prefixes("leave_planning", forbidden)
        self.assert_no_prefixes("scheduling", forbidden)

    def test_no_module_imports_foreign_internals_or_persistence(self) -> None:
        violations: list[str] = []
        for path in (SRC / "agentdsl").rglob("*.py"):
            owner = path.relative_to(SRC / "agentdsl").parts[0]
            for imported in imported_modules(path):
                parts = imported.split(".")
                if len(parts) >= 3 and parts[0] == "agentdsl" and parts[1] != owner:
                    if parts[2] in {"_internal", "domain", "persistence"}:
                        violations.append(f"{path}: {imported}")
        self.assertEqual([], sorted(violations))


if __name__ == "__main__":
    unittest.main()
