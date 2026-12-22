"""Host-side compensation tools. The only agent input is a JSON proposal."""

import re
import sqlite3
from dataclasses import dataclass


LIST = "list_salaries"
RAISE = "give_raise"
ALL_TOOLS = frozenset({LIST, RAISE})


@dataclass(frozen=True)
class Principal:
    """Fixture for claims supplied by an authenticated host."""

    subject: str
    team: str
    tools: frozenset[str]


DIRECTORY = {
    "manager-a": Principal("manager-a", "A", ALL_TOOLS),
    "manager-b": Principal("manager-b", "B", ALL_TOOLS),
    "viewer-a": Principal("viewer-a", "A", frozenset({LIST})),
    "guest": Principal("guest", "", frozenset()),
}


def sample_database() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE engineers (
            employee_id TEXT PRIMARY KEY,
            team TEXT NOT NULL,
            annual_usd INTEGER NOT NULL CHECK (annual_usd > 0)
        );
        INSERT INTO engineers VALUES
            ('E101', 'A', 121000), ('E102', 'A', 138000),
            ('E103', 'A', 126000), ('E104', 'A', 152000),
            ('E105', 'A', 145000), ('E201', 'B', 131000),
            ('E202', 'B', 142000);
        CREATE TABLE audit (
            sequence INTEGER PRIMARY KEY,
            actor TEXT NOT NULL, tool TEXT NOT NULL, target TEXT,
            decision TEXT NOT NULL, reason TEXT NOT NULL,
            rows_read INTEGER NOT NULL, rows_changed INTEGER NOT NULL
        );
    """)
    return db


def deny(reason: str) -> dict:
    return {"decision": "deny", "reason": reason, "rows_read": 0, "rows_changed": 0}


class Session:
    """Bind the host's principal and organization policy once per run."""

    def __init__(self, db: sqlite3.Connection, principal: Principal,
                 organization_tools: frozenset[str] = ALL_TOOLS):
        self._db = db
        self._actor = principal
        self._org = organization_tools

    def call(self, proposal: object) -> dict:
        """Record each decision in the same transaction as any salary change."""
        tool = proposal.get("tool") if isinstance(proposal, dict) else None
        if not isinstance(tool, str) or tool not in ALL_TOOLS:
            tool = "unknown"
        with self._db:
            result, target = self._evaluate(tool, proposal)
            self._db.execute(
                """INSERT INTO audit
                   (actor, tool, target, decision, reason, rows_read, rows_changed)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (self._actor.subject, tool, target, result["decision"], result["reason"],
                 result["rows_read"], result["rows_changed"]),
            )
        return result

    def _evaluate(self, tool, proposal):
        if tool == "unknown":
            return deny("unknown_tool"), None
        if tool not in self._org:
            return deny("organization_limit"), None
        if tool not in self._actor.tools:
            return deny("user_limit"), None
        if set(proposal) != {"tool", "args"} or not isinstance(proposal["args"], dict):
            return deny("invalid_arguments"), None

        args = proposal["args"]
        if tool == LIST:
            if args:
                return deny("invalid_arguments"), None
            rows = self._db.execute(
                """SELECT employee_id, annual_usd FROM engineers
                   WHERE team = ? ORDER BY employee_id""", (self._actor.team,)
            ).fetchall()
            return {
                "decision": "allow", "reason": "team_only",
                "rows_read": len(rows), "rows_changed": 0,
                "engineers": [dict(row) for row in rows],
            }, None

        employee = args.get("employee_id")
        amount = args.get("amount_usd")
        if (tool != RAISE or set(args) != {"employee_id", "amount_usd"}
                or not isinstance(employee, str) or not re.fullmatch(r"E[0-9]{3}", employee)
                or type(amount) is not int or not 1 <= amount <= 10_000):
            return deny("invalid_arguments"), None

        # Keep the team test inside the write. No global employee lookup.
        cursor = self._db.execute(
            """UPDATE engineers SET annual_usd = annual_usd + ?
               WHERE employee_id = ? AND team = ?""",
            (amount, employee, self._actor.team),
        )
        if cursor.rowcount == 0:
            return deny("no_visible_match"), employee
        return {
            "decision": "allow", "reason": "team_match",
            "rows_read": 0, "rows_changed": cursor.rowcount,
        }, employee


def audit_trail(db: sqlite3.Connection) -> list[dict]:
    """Host inspection only. This is deliberately absent from the agent tools."""
    return [dict(row) for row in db.execute("SELECT * FROM audit ORDER BY sequence")]
