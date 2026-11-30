#!/usr/bin/env python3
"""Minimal stdlib test runner for the csv-audit test suite.

Runs every module-level ``test_*`` function found in ``test_*.py`` next to this
file.  If a test function declares a ``tmp_path`` parameter, a fresh temporary
directory (``pathlib.Path``) is created for that test and removed afterwards.

This keeps the whole project — including its tests — runnable with the Python
standard library only (no pytest required).

Usage:
    python3 tests/run_tests.py
"""

import importlib.util
import inspect
import pathlib
import sys
import tempfile
import traceback

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # csv_audit / csv_clean modules
sys.path.insert(0, str(HERE))  # test modules


def _load(path):
    spec = importlib.util.spec_from_file_location(path.stem, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    passed = 0
    failed = 0
    failures = []

    for path in sorted(HERE.glob("test_*.py")):
        module = _load(path)
        for name, fn in sorted(vars(module).items()):
            if not name.startswith("test_") or not inspect.isfunction(fn):
                continue
            params = inspect.signature(fn).parameters
            label = "%s::%s" % (path.stem, name)
            try:
                if "tmp_path" in params:
                    with tempfile.TemporaryDirectory() as tmp:
                        fn(pathlib.Path(tmp))
                else:
                    fn()
            except Exception:
                failed += 1
                failures.append((label, traceback.format_exc()))
                print("FAIL %s" % label)
            else:
                passed += 1
                print("ok   %s" % label)

    for label, tb in failures:
        print("\n--- %s ---\n%s" % (label, tb))

    print("\n%d passed, %d failed" % (passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
