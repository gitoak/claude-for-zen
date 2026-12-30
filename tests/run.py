#!/usr/bin/env python3
"""Runs the tests, each group in its own Zen. Usage: run.py [part of a test name ...]"""
import concurrent.futures
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOBS = int(os.environ.get("JOBS", 6))
GROUP = 4


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item.id()


def run(names):
    command = [sys.executable, "-B", "-m", "unittest", *names]
    try:
        result = subprocess.run(command, cwd=HERE, capture_output=True, text=True, timeout=60)
        return result.returncode, result.stderr
    except subprocess.TimeoutExpired as error:
        return 1, f"TIMEOUT: {names}\n{(error.stderr or b'').decode()}"


def main():
    sys.path.insert(0, str(HERE))
    names = list(flatten(unittest.defaultTestLoader.discover(str(HERE))))
    if words := sys.argv[1:]:
        names = [name for name in names if any(word in name for word in words)]
    by_class = {}
    for name in names:
        by_class.setdefault(name.rsplit(".", 1)[0], []).append(name)
    groups = [tests[i:i + GROUP] for tests in by_class.values() for i in range(0, len(tests), GROUP)]
    with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
        failed = 0
        jobs = {pool.submit(run, group): group for group in groups}
        for done in concurrent.futures.as_completed(jobs):
            code, output = done.result()
            if code:
                failed += 1
                print(output.split("Timeout (0:")[0], flush=True)
                if "Timeout (0:" in output:
                    print("HANGS in", *[line for line in output.splitlines() if "/tests/" in line], *jobs[done], sep="\n", flush=True)
    print(f"{len(names)} tests in {len(groups)} groups, {failed} groups failed")
    sys.exit(bool(failed) or not names)


if __name__ == "__main__":
    main()
