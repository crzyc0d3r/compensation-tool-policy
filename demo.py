"""Replay agent calls in a new, synthetic compensation database."""

import argparse
import json
import sys
from contextlib import closing

from policy import ALL_TOOLS, DIRECTORY, LIST, RAISE, Session, audit_trail, sample_database


DEMO = [
    {"tool": LIST, "args": {}},
    {"tool": RAISE, "args": {"employee_id": "E201", "amount_usd": 2500}},
    {"tool": RAISE, "args": {"employee_id": "E103", "amount_usd": 2500}},
    {"tool": LIST, "args": {}},
]


def replay(calls, actor="manager-a", read_only=False):
    organization = frozenset({LIST}) if read_only else ALL_TOOLS
    with closing(sample_database()) as db:
        session = Session(db, DIRECTORY[actor], organization)
        results = [session.call(proposal) for proposal in calls]
        return {
            "actor": actor,
            "organization_tools": sorted(organization),
            "results": results,
            "audit": audit_trail(db),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor", choices=sorted(DIRECTORY), default="manager-a",
                        help="Simulate a host-authenticated account.")
    parser.add_argument("--read-only", action="store_true",
                        help="Limit the entire organization to salary reads.")
    parser.add_argument("--stdin", action="store_true",
                        help="Read a JSON array of agent calls instead of the demo.")
    args = parser.parse_args()
    calls = DEMO
    if args.stdin:
        try:
            calls = json.load(sys.stdin)
        except ValueError:
            parser.error("Expected valid JSON on standard input.")
        if not isinstance(calls, list):
            parser.error("Expected an array of calls.")
    print(json.dumps(replay(calls, args.actor, args.read_only), indent=2))


if __name__ == "__main__":
    main()
