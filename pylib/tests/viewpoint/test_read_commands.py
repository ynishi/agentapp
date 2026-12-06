"""The viewpoint app's id and read commands, run in process on an in-memory ledger."""

import unittest
from typing import Any

from agentapp.domain.actor import Actor, ActorKind
from agentapp.domain.outcome import AppliedRun, ErrorInfo, FailedRun, OkRun, Outcome, Status
from agentapp.domain.record import TransitionRef, make_record
from agentapp.management import run_command, use_app
from agentapp.testing import MemoryLedger, make_test_runtime
from tests.domain.samples import call, invocation
from viewpoint.machine import MACHINE

AI = Actor(ActorKind.AI, "bot")
HUMAN = Actor(ActorKind.HUMAN, "alice")


class ViewpointCase(unittest.TestCase):
    def setUp(self) -> None:
        self.ledger = MemoryLedger()

    def run_as(self, actor: Actor, name: str, *args: str, **options: str) -> Outcome:
        runtime = make_test_runtime(actor=actor, ledger=self.ledger)
        with use_app("viewpoint", runtime=runtime):
            return run_command(name, *args, **options)

    def ok(self, actor: Actor, name: str, *args: str, **options: str) -> OkRun | AppliedRun:
        """The result of a run that succeeded, whether it applied a transition or not."""
        result = self.run_as(actor, name, *args, **options).result
        if not isinstance(result, (OkRun, AppliedRun)):
            self.fail(f"{name} did not succeed: {result}")
        return result

    def failed(self, name: str, *args: str) -> ErrorInfo:
        result = self.run_as(AI, name, *args).result
        if not isinstance(result, FailedRun):
            self.fail(f"{name} did not fail: {result}")
        return result.error

    def data(self, name: str, *args: str, **options: str) -> dict[str, Any]:
        return dict(self.ok(AI, name, *args, **options).data)

    def propose(self, title: str, check: str) -> str:
        return str(self.ok(AI, "propose", title, check=check).data["subject"])


class ProposeIdsTest(ViewpointCase):
    def test_propose_ids_count_up(self) -> None:
        self.assertEqual(self.propose("One", "c1"), "V-1")
        self.assertEqual(self.propose("Two", "c2"), "V-2")

    def test_a_refused_propose_does_not_use_an_id(self) -> None:
        self.propose("One", "c1")
        self.assertEqual(self.run_as(AI, "adopt", "V-1", reason="x").status, Status.REFUSED)
        self.assertEqual(self.propose("Two", "c2"), "V-2")


class ReadCommandsTest(ViewpointCase):
    def setUp(self) -> None:
        super().setUp()
        self.propose("Errors documented", "every function documents its errors")  # V-1
        self.propose("Names are short", "no name is longer than 30 characters")  # V-2
        self.propose("No dead code", "nothing unused is left in")  # V-3
        self.ok(HUMAN, "adopt", "V-1", reason="fine")
        self.ok(HUMAN, "adopt", "V-2", reason="fine")
        self.ok(HUMAN, "reject", "V-3", reason="no")
        self.ok(AI, "revise", "V-1", check="every function documents the errors it raises")

    def test_list(self) -> None:
        self.assertEqual(
            self.data("list")["viewpoints"],
            [
                {"id": "V-1", "title": "Errors documented", "state": "revising"},
                {"id": "V-2", "title": "Names are short", "state": "active"},
                {"id": "V-3", "title": "No dead code", "state": "rejected"},
            ],
        )

    def test_list_by_state(self) -> None:
        found = self.data("list", state="revising")["viewpoints"]
        self.assertEqual([v["id"] for v in found], ["V-1"])
        self.assertEqual(self.data("list", state="retired")["viewpoints"], [])
        self.assertEqual(self.run_as(AI, "list", "--state", "proposed").status, Status.OK)
        self.assertEqual(self.run_as(AI, "list", "--state", "nonsense").status, Status.UNUSABLE)

    def test_list_writes_one_line_per_viewpoint(self) -> None:
        text = self.ok(AI, "list").text
        self.assertIn("V-2\tNames are short\tactive", text)
        self.assertEqual(len(text.strip().splitlines()), 3)

    def test_show_a_viewpoint_being_revised_has_both_checks(self) -> None:
        self.assertEqual(
            self.data("show", "V-1"),
            {
                "id": "V-1",
                "title": "Errors documented",
                "check": "every function documents its errors",
                "proposed": "every function documents the errors it raises",
                "state": "revising",
            },
        )

    def test_show_gives_only_what_the_state_has(self) -> None:
        self.assertEqual(
            self.data("show", "V-2"),
            {
                "id": "V-2", "title": "Names are short",
                "check": "no name is longer than 30 characters", "state": "active",
            },
        )
        self.assertEqual(
            self.data("show", "V-3"), {"id": "V-3", "title": "No dead code", "state": "rejected"}
        )

    def test_show_an_unknown_viewpoint_fails(self) -> None:
        self.assertIn("V-9", self.failed("show", "V-9").what)

    def test_checklist_still_lists_a_viewpoint_while_it_is_revising(self) -> None:
        self.assertEqual(
            self.data("checklist")["checks"],
            [
                {
                    "id": "V-1", "title": "Errors documented",
                    "check": "every function documents its errors",
                },
                {
                    "id": "V-2", "title": "Names are short",
                    "check": "no name is longer than 30 characters",
                },
            ],
        )
        self.assertIn("- [ ] Errors documented: every function documents its errors",
                      self.ok(AI, "checklist").text)

    def test_checklist_follows_a_revision_that_is_adopted_and_drops_a_retired_one(self) -> None:
        self.ok(HUMAN, "adopt", "V-1", reason="better")
        self.ok(HUMAN, "retire", "V-2", reason="gone")
        self.assertEqual(
            self.data("checklist")["checks"],
            [{
                "id": "V-1", "title": "Errors documented",
                "check": "every function documents the errors it raises",
            }],
        )

    def test_checklist_after_a_revision_is_declined_has_the_old_check(self) -> None:
        self.ok(HUMAN, "decline", "V-1", reason="not better")
        (first, _) = self.data("checklist")["checks"]
        self.assertEqual(first["check"], "every function documents its errors")
        self.assertEqual(self.data("show", "V-1")["state"], "active")

    def test_search_matches_title_or_any_check_in_any_case(self) -> None:
        def ids(text: str) -> list[str]:
            return [v["id"] for v in self.data("search", text)["viewpoints"]]

        self.assertEqual(ids("NAMES"), ["V-2"])  # a title
        self.assertEqual(ids("30 characters"), ["V-2"])  # the check in force
        self.assertEqual(ids("it raises"), ["V-1"])  # the check proposed
        self.assertEqual(ids("DOCUMENTS"), ["V-1"])
        self.assertEqual(ids("dead code"), ["V-3"])
        self.assertEqual(ids("nothing unused"), [])  # a rejected viewpoint has no check
        self.assertEqual(ids("zzz"), [])
        found = self.data("search", "names")["viewpoints"]
        self.assertEqual(found, [{"id": "V-2", "title": "Names are short", "state": "active"}])

    def test_stats_counts_every_state(self) -> None:
        self.assertEqual(
            self.data("stats"),
            {
                "counts": {
                    "proposed": 0, "active": 1, "revising": 1, "rejected": 1, "retired": 0,
                },
                "total": 3,
                "unreadable": 0,
            },
        )
        self.assertEqual(tuple(self.data("stats")["counts"]), MACHINE.states)

    def test_the_read_commands_leave_no_subject_behind(self) -> None:
        for name, args in (("list", ()), ("show", ("V-1",)), ("checklist", ()),
                           ("search", ("x",)), ("stats", ())):
            self.ok(AI, name, *args)
        self.assertEqual(self.propose("Next", "c"), "V-4")


class EmptyLedgerTest(ViewpointCase):
    def test_every_read_command_works_with_no_viewpoint(self) -> None:
        self.assertEqual(self.data("list"), {"viewpoints": []})
        self.assertEqual(self.data("checklist"), {"checks": [], "unreadable": []})
        self.assertEqual(self.data("search", "x"), {"viewpoints": [], "unreadable": []})
        self.assertEqual(self.data("stats")["total"], 0)


class UnreadableTest(ViewpointCase):
    def old_viewpoint(self) -> None:
        """V-1 as a ledger from before transitions kept fields wrote it: no fields at all."""
        records: list = []
        for command, from_state, to_state in (
            ("propose", None, "proposed"), ("adopt", "proposed", "active"),
        ):
            ref = TransitionRef("V-1", command, from_state, to_state)
            records.append(make_record(records, call(invocation(command), Status.OK, ref)))
        self.ledger = MemoryLedger(records)

    def test_one_unreadable_viewpoint_does_not_stop_the_reads_of_the_others(self) -> None:
        self.old_viewpoint()
        self.assertEqual(self.propose("Readable", "a check"), "V-2")
        self.ok(HUMAN, "adopt", "V-2", reason="fine")

        listed = self.data("list")["viewpoints"]
        self.assertEqual(listed[1], {"id": "V-2", "title": "Readable", "state": "active"})
        self.assertEqual(
            (listed[0]["id"], listed[0]["state"], listed[0]["unreadable"]), ("V-1", "active", True)
        )
        self.assertIn("propose it again", listed[0]["fix"])
        self.assertIn("V-1\t(unreadable)\tactive", self.ok(AI, "list").text)
        self.assertEqual([v["id"] for v in self.data("list", state="active")["viewpoints"]],
                         ["V-1", "V-2"])

        checklist = self.data("checklist")
        self.assertEqual(
            checklist, {
                "checks": [{"id": "V-2", "title": "Readable", "check": "a check"}],
                "unreadable": ["V-1"],
            },
        )
        stats = self.data("stats")
        self.assertEqual((stats["counts"]["active"], stats["total"], stats["unreadable"]),
                         (2, 2, 1))
        self.assertEqual([v["id"] for v in self.data("search", "readable")["viewpoints"]], ["V-2"])
        self.assertEqual(self.data("search", "V-1")["viewpoints"], [])

    def test_search_reports_the_unreadable_viewpoints_it_could_not_search(self) -> None:
        self.old_viewpoint()
        found = self.data("search", "nothing matches this")
        self.assertEqual(found, {"viewpoints": [], "unreadable": ["V-1"]})
        self.assertIn("unreadable, not searched: V-1", self.ok(AI, "search", "zzz").text)

    def test_show_an_unreadable_viewpoint_fails_with_what_to_do(self) -> None:
        self.old_viewpoint()
        what = self.failed("show", "V-1").what
        self.assertIn("V-1", what)
        self.assertIn("propose it again", what)


if __name__ == "__main__":
    unittest.main()
