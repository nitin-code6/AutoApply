"""Runs every test and prints a short report: unit tests, end-to-end tests in a real browser, and (with --docker)
the server image.

    cd backend
    ..\\.venv\\Scripts\\python.exe scripts\\test_all.py            unit + end-to-end
    ..\\.venv\\Scripts\\python.exe scripts\\test_all.py --docker   also build and test the server image
    ..\\.venv\\Scripts\\python.exe scripts\\test_all.py --unit     unit tests only (fast)

Exit code 0 means everything passed. Screenshots of every page are in tests_e2e/artifacts/.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def run(name: str, args: list[str], env=None) -> tuple[str, bool, float, str]:
    start = time.time()
    proc = subprocess.run([sys.executable, "-m", "unittest", *args], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    out = proc.stdout + proc.stderr
    summary = next((line for line in reversed(out.splitlines()) if line.startswith(("Ran ", "OK", "FAILED"))), "")
    ran = next((line for line in out.splitlines() if line.startswith("Ran ")), "")
    detail = out if proc.returncode else ""
    return f"{name}: {ran} {summary}".strip(), proc.returncode == 0, time.time() - start, detail


def main():
    suites = [("Unit tests", ["discover", "-s", "tests", "-t", "."], None)]
    if "--unit" not in sys.argv:
        suites.append(("End-to-end (browser)", ["tests_e2e.test_e2e"], None))
        suites.append(("Chrome extension", ["tests_e2e.test_extension_e2e"], None))
        suites.append(("New user, start to finish", ["tests_e2e.test_user_flow_e2e"], None))
    if "--docker" in sys.argv:
        suites.append(("Server image (Docker)", ["tests_e2e.test_docker", "-v"], {"JOBBOT_DOCKER_TEST": "1"}))

    results = []
    for name, args, env in suites:
        print(f"Running {name}...", flush=True)
        results.append(run(name, args, env))

    print("\n" + "=" * 60)
    for line, ok, secs, _ in results:
        print(f"{'PASS' if ok else 'FAIL'}  {line}  ({secs:.0f}s)")
    failed = [r for r in results if not r[1]]
    for line, _, _, detail in failed:
        print("\n" + "-" * 60 + f"\n{line}\n" + "\n".join(l for l in detail.splitlines()
                                                           if not l.startswith("[ALERT]"))[-6000:])
    print("=" * 60)
    print("All tests passed." if not failed else f"{len(failed)} suite(s) failed. See details above and tests_e2e/artifacts/.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
