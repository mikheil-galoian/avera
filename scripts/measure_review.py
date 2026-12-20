"""Run from the repo root: PYTHONPATH=src python3 scripts/measure_review.py"""
import hashlib
import json
import random
import subprocess
import time
from pathlib import Path

from avera.web import explanation
from avera.web.server import find_projects, review_project


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def main():
    projects = find_projects(Path("fixtures"))
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    baseline = {}
    for name, path in projects.items():
        start = time.perf_counter()
        review = review_project(name, path, "general")
        elapsed = time.perf_counter() - start
        baseline[name] = digest(review)
        print(json.dumps(dict(name=name, sha=sha, policy=review["policy"],
                              report=baseline[name], gate=review["gate"], rules_s=elapsed)), flush=True)
    rng = random.Random(12)
    for trial in range(1, 6):
        for name in rng.sample(list(projects), len(projects)):
            review = review_project(name, projects[name], "general")
            start = time.perf_counter()
            try:
                explanation.explain(explanation.choices(review))
                status = "accepted"
            except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
                status = type(error).__name__
            elapsed = time.perf_counter() - start
            parity = digest(review) == baseline[name]
            print(json.dumps(dict(name=name, trial=trial, explain_s=elapsed,
                                  status=status, parity=parity)), flush=True)
            if not parity:
                raise RuntimeError("Report changed: " + name)


if __name__ == "__main__":
    main()
