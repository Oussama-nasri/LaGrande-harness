"""Runs every test, in several processes at once: python -m tests

With the "dev" extra installed, the tests that touch the store run a second
time on the DynamoDB one, and the AWS stack is checked. Stopping that store at
every step takes some five minutes more, so it runs only with --all.
"""
import importlib.util
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

JOBS = [f"tests.test_crash.CrashAnywhere.test_crash_points_{n}" for n in (1, 2, 3, 4)]
JOBS += ["tests.test_crash.AtTheSameTime", "tests.test_core", "tests.test_flow", "tests.test_attacks", "tests.test_triage", "tests.test_cloud"]
AGAIN = ["tests.test_crash.AtTheSameTime", "tests.test_flow", "tests.test_attacks", "tests.test_cloud"]
CLOUD = "dynamodb "  # before a job's name: run it on that store


def plan(everything: bool) -> list[str]:
    jobs, missing = list(JOBS), []
    if importlib.util.find_spec("moto"):
        jobs += [CLOUD + j for j in (JOBS[:4] if everything else []) + AGAIN]
    else:
        missing.append("the DynamoDB store")
    if importlib.util.find_spec("aws_cdk"):
        jobs.append("tests.test_infra")
    else:
        missing.append("the AWS stack")
    if missing:
        print(f"Not tested: {' and '.join(missing)}. To include it: pip install -e .[dev]")
    return jobs


def run(job: str) -> tuple[str, int, str, float]:
    start = time.monotonic()
    env = os.environ | {"HARNESS_STORE": "dynamodb" if job.startswith(CLOUD) else ""}
    p = subprocess.run([sys.executable, "-m", "unittest", job.removeprefix(CLOUD)], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return job, p.returncode, p.stderr, time.monotonic() - start


def main() -> int:
    # The list above must name every test file, or a new one would never run.
    here = os.path.dirname(__file__)
    files = {f"tests.{f[:-3]}" for f in os.listdir(here) if f.startswith("test_") and f.endswith(".py")}
    if missing := files - {".".join(j.split(".")[:2]) for j in JOBS} - {"tests.test_infra"}:
        print("Not in tests/__main__.py:", ", ".join(sorted(missing)))
        return 1
    jobs, failed = plan("--all" in sys.argv), 0
    # One core stays free for the rest of the computer.
    with ThreadPoolExecutor(max(1, min(len(jobs), (os.cpu_count() or 2) - 1))) as pool:
        for job, code, output, took in pool.map(run, jobs):
            count = next((line for line in output.splitlines() if line.startswith("Ran ")), "did not run").split(" in ")[0]
            print(f"{'ok  ' if code == 0 else 'FAIL'} {job}: {count}, {took:.0f} s")
            if code:
                failed += 1
                print(output)
    print("All passed." if not failed else f"{failed} of {len(jobs)} groups failed.")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
