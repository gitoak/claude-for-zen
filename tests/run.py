#!/usr/bin/env python3
"""Runs the tests, each group in its own Zen. Usage: run.py [part of a test name ...]

JOBS sets how many run at once. With RETRY=1, a group that fails gets one more try on its own, and the output says so.
That is for slow computers, because many tests depend on how fast a page answers.
"""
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
    failed = []
    with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
        jobs = {pool.submit(run, group): group for group in groups}
        for done in concurrent.futures.as_completed(jobs):
            code, output = done.result()
            if code:
                failed.append(jobs[done])
                print(output.split("Timeout (0:")[0], flush=True)
                if "Timeout (0:" in output:
                    print("HANGS in", *[line for line in output.splitlines() if "/tests/" in line], *jobs[done], sep="\n", flush=True)
    if os.environ.get("RETRY") == "1" and len(failed) <= 2:  # More than that is no coincidence.
        for group in list(failed):
            code, output = run(group)
            if code:
                print("FAILED AGAIN", output, flush=True)
            else:
                failed.remove(group)
                print("PASSED ONLY THE SECOND TIME", *group, sep="\n", flush=True)
    print(f"{len(names)} tests in {len(groups)} groups, {len(failed)} groups failed")
    sys.exit(bool(failed) or not names)


if __name__ == "__main__":
    main()
