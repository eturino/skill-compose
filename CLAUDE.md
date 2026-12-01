# skill-compose

A hand-run maintenance CLI, in Python on purpose: people review it and run it by hand. Design: [`docs/DESIGN.md`](docs/DESIGN.md).

- Gate: `bin/gate` (ruff check, ruff format check, pyright strict, pytest). Nothing lands red.
- `commands/` parses, calls one service method and prints. `services/` holds the rules. Only `repositories/` runs a subprocess, with list arguments and a timeout, and a non-zero exit raises with stderr. `tests/test_architecture.py` checks the subprocess rule.
- Tests fake `Upstream` and `Runner` and never mock a client.
- Data goes to stdout and messages to stderr. Exit 0 clean, 1 findings, 2 usage or tool error. `status --json` is a versioned contract with a test: a breaking change bumps `version`.
- No test touches the network, the real `~/.agents` or a paid agent. Paths come from `Settings`. For a manual run, set `SKILL_COMPOSE_AGENTS_HOME` and `SKILL_COMPOSE_CACHE` to a temp folder.
- Upstream text is untrusted. The agent runs with no tools, and `store.write_draft` checks every path it returns.
