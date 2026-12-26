"""Runs every test, in several processes at once: python -m tests"""
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

JOBS = [f"tests.test_crash.CrashAnywhere.test_crash_points_{n}" for n in (1, 2, 3, 4)]
JOBS += ["tests.test_crash.AtTheSameTime", "tests.test_core", "tests.test_flow", "tests.test_attacks", "tests.test_triage"]


def run(job: str) -> tuple[str, int, str, float]:
    start = time.monotonic()
    p = subprocess.run([sys.executable, "-m", "unittest", job], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return job, p.returncode, p.stderr, time.monotonic() - start


def main() -> int:
    # The list above must name every test file, or a new one would never run.
    here = os.path.dirname(__file__)
    files = {f"tests.{f[:-3]}" for f in os.listdir(here) if f.startswith("test_") and f.endswith(".py")}
    if missing := files - {".".join(j.split(".")[:2]) for j in JOBS}:
        print("Not in tests/__main__.py:", ", ".join(sorted(missing)))
        return 1
    failed = 0
    # One core stays free for the rest of the computer.
    with ThreadPoolExecutor(max(1, min(len(JOBS), (os.cpu_count() or 2) - 1))) as pool:
        for job, code, output, took in pool.map(run, JOBS):
            count = next((line for line in output.splitlines() if line.startswith("Ran ")), "did not run").split(" in ")[0]
            print(f"{'ok  ' if code == 0 else 'FAIL'} {job}: {count}, {took:.0f} s")
            if code:
                failed += 1
                print(output)
    print("All passed." if not failed else f"{failed} of {len(JOBS)} groups failed.")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
