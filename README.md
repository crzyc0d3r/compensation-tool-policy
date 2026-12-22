# Compensation tool policy

What happens when a manager’s assistant proposes a raise for an engineer on another team? Replay four agent tool calls against a synthetic SQLite database. The host checks who is asking and what each tool may do. The manager sees five engineers, the cross-team raise changes zero rows, and an in-team raise succeeds. The last read shows the difference.

This is an independent, offline demonstration inspired by [RetoolOS](https://retool.com/blog/introducing-retoolos) and its [organization and user permission limits](https://docs.retool.com/retoolos/concepts/intro). It uses [SQLite](https://sqlite.org/) through Python’s [sqlite3 module](https://docs.python.org/3/library/sqlite3.html). All records, IDs, amounts and permission fixtures are invented. The replay needs no live model, Retool account, network or credentials.

## Run

Use Python 3.11 or later with the standard SQLite module. Run these commands from the project directory.

```powershell
python -B demo.py
python -B -m unittest -v
```

The CLI prints one JSON document. Compare the first and last entries in `results`, then inspect `audit` to see why each call was allowed or denied. Each run starts with seven engineers in a fresh in-memory database.

| Step | Proposed action | Host decision | Evidence |
| --- | --- | --- | --- |
| 1 | List salaries | Allow | E101 through E105 are visible |
| 2 | Raise E201 by $2,500 | Deny | No visible match, zero rows changed |
| 3 | Raise E103 by $2,500 | Allow | One row changed |
| 4 | List salaries again | Allow | E103 moved from $126,000 to $128,500 |

Try the same calls under a different host configuration.

```powershell
python -B demo.py --actor manager-b
python -B demo.py --actor viewer-a
python -B demo.py --read-only
python -B demo.py --actor guest
```

Manager B sees two engineers and can update E201. Viewer A can read the five team A rows. The organization-wide read-only switch blocks writes even for managers. A guest has no tools.

## Supply your own agent calls

Pipe a JSON array into the CLI. The first call below requests a team override. The host rejects that argument and accepts the next two calls under the default manager A session.

```powershell
'[{"tool":"list_salaries","args":{"team":"B"}},{"tool":"give_raise","args":{"employee_id":"E105","amount_usd":500}},{"tool":"list_salaries","args":{}}]' | python -B demo.py --stdin
```

Only two tools are available. `list_salaries` requires empty arguments. `give_raise` requires an employee ID consisting of E and three digits, plus a whole-dollar increase from 1 to 10,000 per call. Repeated accepted calls apply multiple increases. Each call commits independently, and closing the database discards the run.

## How the host decides

```mermaid
flowchart LR
    H[Host identity and organization limits] --> P[Session policy]
    A[Agent JSON proposal] --> P
    P -->|Read| R[Select team rows]
    P -->|Raise| W[Update ID within team]
    P -->|Reject| D[Denial]
    R --> T[Decision and counts]
    W --> T
    D --> T
    T --> L[SQLite audit record]
    L --> C[Commit and return tool result]
```

The session allows only tools approved by both the organization and the user’s role. Team comes from the host. Each query binds it as a parameter. The update checks the employee ID and team in the same statement. An absent ID and an out-of-scope ID produce the same response.

Each audit entry records sequence, actor, recognized tool, validated target when available, decision, reason and row counts. The log omits salaries, amounts and raw input. If writing the audit entry fails, the database rolls back the salary change. The CLI shows the operator the combined trace. An agent using `Session.call` receives only its individual result.

**Trust boundary.** The operator selects the simulated authenticated principal with `--actor`. Only the JSON proposals represent agent input. A real host would derive identity from an authenticated session, keep the database and audit viewer isolated from the agent, and handle approvals and retries. The example implements no identity service or durable payroll workflow.

## Code map

| File | Responsibility |
| --- | --- |
| [demo.py](demo.py) | Selects a host identity, replays the example or stdin proposals through a session, and prints the operator trace. |
| [policy.py](policy.py) | Seeds the database, checks the two permission limits, validates arguments, executes scoped queries and stores the audit trail. |
| [test_policy.py](test_policy.py) | Exercises the CLI and session, inspects all seven database rows, and forces a logging failure to test rollback. |
| [requirements.txt](requirements.txt) | Documents the standard-library runtime. |
| [.gitignore](.gitignore) | Excludes local environments, caches, logs and generated output. |
