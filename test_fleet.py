import unittest

from fleet import allocate, policy, summarize

P = dict(
    id="a",
    provider="github-standard",
    approved=True,
    free_only=True,
    hard_stop=True,
    asof=50,
    slots=2,
    seconds=120,
    overhead=10,
    limit=90,
    delay=0,
    repos=["r", "s"],
    profiles=["linux"],
)
R = dict(
    id="x", kind="ci", repo="r", profile="linux", seconds=50, public=True, wait=200
)


class Tests(unittest.TestCase):
    def test_budget(self):
        self.assertEqual(
            [
                x["pool"]
                for x in allocate([R, dict(R, id="y")], [dict(P, seconds=119)], 100)
            ],
            ["a", None],
        )

    def test_fair(self):
        result = allocate(
            [R, dict(R, id="y"), dict(R, id="z", repo="s", wait=0)], [P], 100
        )
        self.assertEqual([x["id"] for x in result], ["x", "z", "y"])

    def test_block(self):
        for patch in [
            dict(asof=101),
            dict(asof=0),
            dict(approved=False),
            dict(hard_stop=False),
            dict(free_only=False),
            dict(provider="local"),
            dict(slots=0),
            dict(repos=[]),
            dict(profiles=[]),
        ]:
            self.assertIsNone(
                allocate(
                    [R], [dict(P, **patch)], 351 if patch.get("asof") == 0 else 100
                )[0]["pool"]
            )

    def test_no_quantum(self):
        for r in (dict(R, kind="qpu"), dict(R, public=False), dict(R, seconds=-1)):
            self.assertIsNone(allocate([r], [P], 100)[0]["pool"])

    def test_fallback(self):
        self.assertEqual(
            allocate(
                [dict(R, public=False)], [P, dict(P, id="b", provider="circleci")], 100
            )[0]["pool"],
            "b",
        )

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            allocate([R], [P, P], 100)

    def test_pressure(self):
        self.assertEqual(
            policy(
                [summarize("a", [dict(status="completed", conclusion="failure")], 100)]
            )["workers"],
            2,
        )
        self.assertEqual(policy([dict(error="missing")])["workers"], 1)
        self.assertEqual(
            policy(
                [
                    summarize(
                        "a",
                        [
                            dict(
                                status="queued",
                                conclusion=None,
                                created_at="1970-01-01T00:00:01Z",
                            )
                        ],
                        300,
                    )
                ]
            )["workers"],
            1,
        )


class QueueScope(unittest.TestCase):
    def test_external_queue_does_not_starve_cloud(self):
        from unittest.mock import patch
        from fleet import separate

        rows = [
            dict(
                status="queued",
                id=1,
                created_at="1970-01-01T00:00:00Z",
                conclusion=None,
            )
        ]
        for labels, workers in [
            (["self-hosted"], 2),
            (["ubuntu-latest"], 1),
            ([], 1),
            (["instabox-medium"], 2),
        ]:
            with patch(
                "fleet.get",
                return_value=dict(
                    total_count=1, jobs=[dict(status="queued", labels=labels)]
                ),
            ):
                ext, age = separate("a", rows, 400)
                self.assertEqual(
                    policy(
                        [dict(queued=1, oldest=400, external=ext, standard_age=age)]
                    )["workers"],
                    workers,
                )
