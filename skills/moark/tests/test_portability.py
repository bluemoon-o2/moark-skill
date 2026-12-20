"""Verify the CLI needs only stock CPython 3.12+ standard library."""
import ast
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
SCRIPTS = os.path.abspath(os.path.join(HERE, "..", "scripts"))
LOCAL_MODULES = {
    name[:-3] for name in os.listdir(SCRIPTS)
    if name.endswith(".py") and name != "__init__.py"
}


def imported_roots(path):
    tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and not node.level:
            if node.module:
                roots.add(node.module.split(".", 1)[0])
    return roots


class TestPortability(unittest.TestCase):
    def test_scripts_import_only_stdlib_or_local_modules(self):
        stdlib = set(getattr(sys, "stdlib_module_names", ()))
        self.assertTrue(stdlib, "sys.stdlib_module_names is unavailable")
        for name in sorted(LOCAL_MODULES):
            path = os.path.join(SCRIPTS, name + ".py")
            for root in imported_roots(path):
                if root in LOCAL_MODULES or root == "__future__":
                    continue
                self.assertIn(
                    root, stdlib,
                    f"{name}.py imports non-stdlib module {root!r}",
                )

    def test_stock_python_without_site_or_environment(self):
        if not os.path.exists("/usr/bin/python3.12"):
            self.skipTest("system python3.12 not available")
        with tempfile.TemporaryDirectory() as home:
            env = {"PATH": "/usr/bin:/bin", "HOME": home}
            result = subprocess.run(
                ["/usr/bin/python3.12", "-S", "-E", "scripts/moark.py", "--version"],
                cwd=os.path.dirname(SCRIPTS),
                env=env,
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("moark 1.0", result.stdout)


if __name__ == "__main__":
    unittest.main()
