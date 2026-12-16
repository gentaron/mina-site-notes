"""Bounded CI diagnostics only. Never fetch code, execute commands or re-run a job."""

import concurrent.futures as cf
import os
import time
from fleet import OWNER, allocate, get, scan


def audit(request):
    name, run = request["id"].split("/")
    try:
        jobs = get(f"repos/{OWNER}/{name}/actions/runs/{int(run)}/jobs?per_page=30")[
            "jobs"
        ]
        if any(j["status"] == "queued" and "self-hosted" in j["labels"] for j in jobs):
            return "self-hosted queue"
        if any(j["status"] == "queued" for j in jobs):
            return "waiting for runner or concurrency"
        if any(j["conclusion"] == "failure" and j["steps"] for j in jobs):
            return "step failure, inspect CI"
        if any(j["conclusion"] == "failure" for j in jobs):
            return "failed without steps, inspect admission"
        return "no active failure in sampled jobs"
    except Exception:
        return "unknown"


def main():
    rows = scan()
    now = int(time.time())
    todo = []
    import random

    random.Random(now // 21600).shuffle(rows)
    for idx, r in enumerate(rows):
        for run in r.get("targets", []):
            todo.append(
                dict(
                    id=f"{r['repo']}/{run}",
                    repo=r["repo"],
                    profile="api",
                    public=True,
                    wait=(r["oldest"] + 1) * 1000 - idx,
                    kind="ci",
                    seconds=12,
                )
            )
    print("sampled", len(rows), "requests", len(todo))
    if not todo:
        return
    # Two simultaneous read-only diagnostics on our own public standard runner.
    pool = dict(
        id="monitor",
        provider="github-standard",
        profiles=["api"],
        repos=[r["repo"] for r in rows],
        asof=now,
        slots=2,
        seconds=120,
        limit=12,
        delay=0,
        overhead=0,
        approved=True,
        hard_stop=True,
        free_only=True,
    )
    rounds = []
    with cf.ThreadPoolExecutor(max_workers=2) as workers:
        for _ in range(5):
            if not todo or time.time() - now > 90:
                break
            grants = allocate(todo, [pool], int(time.time()))
            selected = {g["id"] for g in grants if g["pool"]}
            if not selected:
                break
            batch = [r for r in todo if r["id"] in selected]
            todo = [r for r in todo if r["id"] not in selected]
            for r, state in zip(batch, workers.map(audit, batch)):
                rounds.append(f"- {r['id']} — {state}")
    print(*rounds, sep="\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        print(
            "## Bounded diagnostics", *rounds, f"Deferred {len(todo)}", sep="\n", file=f
        )


if __name__ == "__main__":
    main()
