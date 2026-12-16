# Fleet CI

Public CI monitor and CPU budget action. The scheduled job samples the most recent 30 Actions runs per active public repository every six hours. Read its job summary for waiting runs and oldest age. A failed workflow is not evidence of runner shortage. Age includes approvals and concurrency waits. A question mark means telemetry was unavailable.

Pin this composite action to a reviewed commit and use its workers output to limit parallel tests on the caller's existing standard Linux runner. No checkout of other projects, secrets, workflow reruns, dispatches or QPU access. The policy chooses one worker on incomplete data, three or more waiting runs or a wait of two minutes. Otherwise two. This is a soft cap inside each runner, not a measurement of unused physical CPUs.

## Offline allocation

Run `python3 fleet.py --plan snapshot.json` on a trusted cloud controller. See test_fleet.py for request and pool fields. Use Unix seconds for asof. Supply only verified provider quotas, conservative per-job bounds and approved repository lists. The plan prioritizes fewer grants per project, scarce compatible pools and longer waits. It decrements slots and seconds within one snapshot. A plan is not a lease. Never dispatch twice from the same snapshot. No auto-dispatch to third parties. GitHub standard targets require a public caller. Keep private inventory and provider credentials outside this repository.

Run `python3 -m unittest -v` offline.

## Original record

# ミナ・エウレカ サイトの準備記録

## 対象

ミナ・エウレカのサイトに関する記録用リポジトリです。現時点の収録物は本書です。


## Live diagnostics

The monitor distributes two concurrent read-only diagnostic workers across up to ten public projects per run. Waiting runs come first. Each project gets at most one inspection of job metadata, with a fallback to recent failures. No build is rerun. Reports are samples, not account-wide quota measurements. Other providers are planning-only and require trusted capacity snapshots.

A wait counts against the standard pool unless every unfinished job on a complete job list explicitly requests self-hosted or InstaBox. External waits are reported separately.
