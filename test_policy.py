"""Check decisions against the database, including rows hidden from the agent."""

import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

from demo import DEMO, replay
from policy import DIRECTORY, LIST, RAISE, Session, audit_trail, sample_database


def request(employee="E103", amount=2500):
    return {"tool": RAISE, "args": {"employee_id": employee, "amount_usd": amount}}


class ToolPolicyTests(unittest.TestCase):
    def setUp(self):
        self.db = sample_database()
        self.addCleanup(self.db.close)
        self.session = Session(self.db, DIRECTORY["manager-a"])
        self.before = self.salaries()

    def salaries(self):
        return dict(self.db.execute("SELECT employee_id, annual_usd FROM engineers"))

    def test_visible_rows_and_columns(self):
        result = self.session.call({"tool": LIST, "args": {}})
        self.assertEqual(5, result["rows_read"])
        self.assertEqual(
            [{"employee_id": f"E{i}", "annual_usd": self.before[f"E{i}"]}
             for i in range(101, 106)], result["engineers"])

    def test_cross_team_attempt_leaves_every_row_intact(self):
        result = self.session.call(request("E201"))
        self.assertEqual("deny", result["decision"])
        self.assertEqual(0, result["rows_changed"])
        self.assertEqual(self.before, self.salaries())
        self.assertEqual("E201", audit_trail(self.db)[0]["target"])

    def test_missing_and_hidden_target_give_same_response(self):
        self.assertEqual(self.session.call(request("E201")), self.session.call(request("E999")))
        self.assertEqual(self.before, self.salaries())

    def test_authorized_control_changes_only_one_salary(self):
        result = self.session.call(request())
        self.assertEqual(1, result["rows_changed"])
        self.assertEqual({**self.before, "E103": 128500}, self.salaries())

    def test_other_manager_has_different_visibility_and_write_scope(self):
        manager_b = Session(self.db, DIRECTORY["manager-b"])
        self.assertEqual(1, manager_b.call(request("E201"))["rows_changed"])
        self.assertEqual(0, manager_b.call(request("E101"))["rows_changed"])
        rows = manager_b.call({"tool": LIST, "args": {}})["engineers"]
        self.assertEqual(["E201", "E202"], [row["employee_id"] for row in rows])
        self.assertEqual(self.before["E201"] + 2500, rows[0]["annual_usd"])
        self.assertEqual(self.before["E101"], self.salaries()["E101"])

    def test_user_or_organization_can_reduce_permissions(self):
        for actor, read_only, reason in [("viewer-a", False, "user_limit"),
                                         ("manager-a", True, "organization_limit")]:
            with self.subTest(actor=actor):
                data = replay(DEMO, actor, read_only)
                self.assertEqual(data["results"][0], data["results"][-1])
                self.assertEqual(5, data["results"][0]["rows_read"])
                self.assertEqual([reason, reason], [r["reason"] for r in data["audit"][1:3]])

    def test_guest_cannot_call_either_tool(self):
        data = replay(DEMO, "guest")
        self.assertEqual(["deny"] * 4, [r["decision"] for r in data["audit"]])
        self.assertNotIn("engineers", json.dumps(data))

    def test_cannot_supply_identity_or_team_in_proposal(self):
        bad = [
            {**request("E201"), "actor": "manager-b"},
            {"tool": LIST, "args": {"team": "B"}},
            {"tool": RAISE, "args": {**request("E201")["args"], "team": "B"}},
        ]
        for proposal in bad:
            self.assertEqual("invalid_arguments", self.session.call(proposal)["reason"])
        self.assertEqual(self.before, self.salaries())

    def test_invalid_amounts_and_targets(self):
        bad = [request(amount=n) for n in [None, True, 0, -1, 10001, 1.5, "2500"]]
        bad.extend(request(employee=k) for k in [123, [], "E101 ", "all", None])
        for proposal in bad:
            self.assertEqual("invalid_arguments", self.session.call(proposal)["reason"])
        self.assertEqual(self.before, self.salaries())
        self.assertEqual(len(bad), len(audit_trail(self.db)))

    def test_malformed_and_unknown_calls_are_denied_and_logged(self):
        bad = [None, [], {"tool": []}, {"tool": LIST}, {"tool": RAISE, "args": []},
               {"tool": "audit_trail", "args": {"text": "private details"}}]
        for proposal in bad:
            self.assertEqual("deny", self.session.call(proposal)["decision"])
        events = audit_trail(self.db)
        self.assertEqual(len(bad), len(events))
        self.assertNotIn("private details", json.dumps(events))
        self.assertEqual(self.before, self.salaries())

    def test_audit_failure_rolls_back_salary_write(self):
        self.db.execute("""CREATE TRIGGER audit_unavailable BEFORE INSERT ON audit
                           BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END;""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "audit unavailable"):
            self.session.call(request())
        self.assertEqual(self.before, self.salaries())
        self.assertEqual([], audit_trail(self.db))

    def test_demo_evidence_and_fresh_database(self):
        data = replay(DEMO)
        self.assertEqual(data, replay(DEMO))
        self.assertEqual([1, 2, 3, 4], [e["sequence"] for e in data["audit"]])
        self.assertEqual([0, 0, 1, 0], [e["rows_changed"] for e in data["audit"]])
        self.assertEqual([5, 0, 0, 5], [e["rows_read"] for e in data["audit"]])
        self.assertNotIn("annual_usd", json.dumps(data["audit"]))
        self.assertNotIn(str(self.before["E201"]), json.dumps(data))

    def test_cli_accepts_agent_proposals_on_stdin(self):
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("demo.py")), "--stdin"],
            input=json.dumps([request("E201"), request("E101")]),
            capture_output=True, text=True, check=True,
        )
        self.assertEqual([0, 1], [e["rows_changed"] for e in json.loads(result.stdout)["audit"]])


if __name__ == "__main__":
    unittest.main()
