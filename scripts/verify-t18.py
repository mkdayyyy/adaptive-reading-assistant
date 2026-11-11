"""Run backend regression/acceptance tests and save a machine-readable report."""

from datetime import datetime, timezone
from importlib.metadata import version
import io
import json
from pathlib import Path
import platform
import sqlite3
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEST_FILES = ("test_backend.py", "test_uploads.py", "test_sessions.py")


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def main():
    stream = io.StringIO()
    loader = unittest.TestLoader()
    suite = unittest.TestSuite(
        loader.discover(str(ROOT / "tests"), pattern=name) for name in TEST_FILES
    )
    result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=RecordedResult).run(suite)
    out = ROOT / "docs/t18/evidence"
    out.mkdir(parents=True, exist_ok=True)
    (out / "unittest.txt").write_text(stream.getvalue(), encoding="utf-8")
    report = {"verified_at": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
              "sqlite": sqlite3.sqlite_version, "dependencies": {name: version(name) for name in ("fastapi", "pydantic", "httpx", "jsonschema")},
              "test_files": list(TEST_FILES),
              "tests_run": result.testsRun, "passed": len(result.passed), "failed": len(result.failures),
              "errors": len(result.errors), "skipped": len(result.skipped), "passed_tests": result.passed,
              "failures": [{"test": test.id(), "traceback": trace} for test, trace in result.failures + result.errors]}
    (out / "unittest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(result.passed)}/{result.testsRun} passed; report: docs/t18/evidence/unittest.json")
    if not result.wasSuccessful():
        print(stream.getvalue())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
