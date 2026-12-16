"""Read-only GitHub queue observer and bounded CI capacity planner."""

import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import time
import urllib.request

OWNER = "gentaron"
VALID = re.compile(r"[a-zA-Z0-9_.-]+")
PENDING = {"queued", "requested", "pending"}


def get(path):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ci-capacity-monitor",
    }
    if os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    req = urllib.request.Request("https://api.github.com/" + path, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.load(res)


def inventory():
    names = []
    for page in range(1, 11):
        records = get(f"users/{OWNER}/repos?type=owner&per_page=100&page={page}")
        for x in records:
            if (
                x["private"] is False
                and not x["archived"]
                and x["owner"]["login"] == OWNER
                and VALID.fullmatch(x["name"])
            ):
                names.append(x["name"])
        if len(records) < 100:
            return sorted(set(names))
    raise ValueError("inventory truncated")


def summarize(name, runs, now):
    waits = [
        max(
            0,
            int(
                now
                - dt.datetime.fromisoformat(
                    x["created_at"].replace("Z", "+00:00")
                ).timestamp()
            ),
        )
        for x in runs
        if x["status"] in PENDING
    ]
    return dict(
        repo=name,
        queued=len(waits),
        oldest=max(waits, default=0),
        running=sum(x["status"] == "in_progress" for x in runs),
        failures=sum(x["conclusion"] == "failure" for x in runs),
        sample=len(runs),
    )


def separate(name, rows, now):
    # Only exclude a run if every outstanding job explicitly requests another pool.
    standard = []
    external = 0
    for x in rows:
        if x["status"] not in PENDING:
            continue
        jobs = get(
            f"repos/{OWNER}/{name}/actions/runs/{int(x['id'])}/jobs?per_page=100"
        )
        active = [j for j in jobs["jobs"] if j["status"] != "completed"]
        if (
            active
            and len(jobs["jobs"]) == jobs["total_count"]
            and all(
                any(
                    l == "self-hosted" or l.startswith("instabox-") for l in j["labels"]
                )
                for j in active
            )
        ):
            external += 1
        else:
            standard.append(x)
    return external, summarize(name, standard, now)["oldest"]


def observe(name):
    try:
        rows = get(f"repos/{OWNER}/{name}/actions/runs?per_page=30")["workflow_runs"]
        r = summarize(name, rows, time.time())
        waiting = [x["id"] for x in rows if x["status"] in PENDING]
        failed = [x["id"] for x in rows if x["conclusion"] == "failure"]
        r["targets"] = (waiting + failed)[:1]
        r["external"], r["standard_age"] = separate(name, rows, time.time())
        return r
    except Exception as e:
        return dict(repo=name, error=type(e).__name__)


def scan():
    names = inventory()
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(observe, names))


def policy(rows):
    known = [r for r in rows if "error" not in r]
    external = sum(r.get("external", 0) for r in known)
    queued = sum(r["queued"] for r in known) - external
    oldest = max((r.get("standard_age", r["oldest"]) for r in known), default=0)
    if not known or len(known) != len(rows):
        mode = "partial"
    elif queued >= 3 or oldest >= 120:
        mode = "busy"
    else:
        mode = "normal"
    return dict(
        mode=mode,
        external_waits=external,
        workers=2 if mode == "normal" else 1,
        queued=queued,
        oldest=oldest,
        observed=len(known),
        total=len(rows),
    )


def allocate(requests, pools, now):
    """One trusted snapshot. Reserve seconds and slots in this plan only."""
    names = [p["id"] for p in pools]
    if len(set(names)) != len(names):
        raise ValueError("duplicate pool")
    ids = [r["id"] for r in requests]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate request")
    available = [
        dict(p)
        for p in pools
        if p["provider"] in ("github-standard", "circleci", "instabox")
        and p["approved"] is True
        and p["free_only"] is True
        and p["hard_stop"] is True
        and all(
            type(p[k]) is int and p[k] >= 0
            for k in ("asof", "slots", "seconds", "overhead", "limit", "delay")
        )
        and 0 <= now - p["asof"] <= 300
    ]

    def options(r):
        return [
            p
            for p in available
            if r["kind"] == "ci"
            and isinstance(p["repos"], list)
            and isinstance(p["profiles"], list)
            and r["repo"] in p["repos"]
            and r["profile"] in p["profiles"]
            and p["slots"]
            and type(r["seconds"]) is int
            and 0 < r["seconds"] <= p["limit"]
            and r["seconds"] + p["overhead"] <= p["seconds"]
            and (p["provider"] != "github-standard" or r["public"] is True)
        ]

    result = []
    todo = list(requests)
    assigned = {}
    while todo:
        r = min(
            todo,
            key=lambda r: (
                assigned.get(r["repo"], 0),
                len(options(r)),
                -r["wait"],
                r["id"],
            ),
        )
        todo.remove(r)
        choice = min(
            options(r),
            key=lambda p: (p["delay"] + p["overhead"], -p["slots"], p["id"]),
            default=None,
        )
        if choice:
            choice["slots"] -= 1
            choice["seconds"] -= r["seconds"] + choice["overhead"]
            assigned[r["repo"]] = assigned.get(r["repo"], 0) + 1
        result.append(dict(id=r["id"], pool=choice["id"] if choice else None))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan")
    args = parser.parse_args()
    if args.plan:
        with open(args.plan) as stream:
            snapshot = json.load(stream)
        print(
            json.dumps(
                allocate(snapshot["requests"], snapshot["pools"], int(time.time()))
            )
        )
        return
    rows = scan()
    p = policy(rows)
    print(json.dumps(p))
    lines = [
        "## Public CI pressure",
        str(p),
        "",
        "Repository | Waiting runs | Oldest (s) | Running | Failed in latest 30",
        "---|---:|---:|---:|---:",
    ]
    for r in sorted(rows, key=lambda r: -r.get("oldest", 0)):
        lines.append(
            " | ".join(
                str(r.get(k, "?"))
                for k in ("repo", "queued", "oldest", "running", "failures")
            )
        )
    report = "\n".join(lines)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            print(report, file=f)
    else:
        print(report)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            print(f"workers={p['workers']}", file=f)
    if not p["observed"]:
        raise SystemExit("No visibility")


if __name__ == "__main__":
    main()
