# Dependency State

Last reviewed: 2026-12-01

Dependency policy and the log of upgrade passes.
Full per-pass detail lives in `git log -p DEPENDENCIES.md uv.lock`.

## House rules

- **Package manager:** uv (`uv.lock`). Python 3.15 from `.python-version`; `requires-python = ">=3.12"`.
- **Age gate:** 5 days, `pyproject.toml` `[tool.uv] exclude-newer = "5 days"` (the lockfile records it as `exclude-newer-span = "P5D"`). An upgrade is `uv lock --upgrade`, which never resolves past the gate.
- **Green gate:** `bin/gate` (ruff check, ruff format check, pyright strict, pytest).
- **CI:** `.github/workflows/gate.yml` runs `bin/gate` on Python 3.12 and 3.15. Actions are pinned by SHA with the tag in a comment, and uv by exact version (`setup-uv` `version:`), kept equal to the local uv. No deploy.
- **Dev ranges are unpinned** (`pyright`, `pytest`, `ruff` in the `dev` group): the lockfile is the only pin. A ruff minor can add lint rules under `select = ["ALL"]`, so a red `ruff check` after a bump is a rule to fix or ignore with a reason, not a code regression.

## Why these packages are here

No runtime dependencies.

| Package | Range | Why |
| --- | --- | --- |
| `ruff` | any (dev) | Lint and format, `select = ["ALL"]`. |
| `pyright` | any (dev) | Strict type check. Pulls `nodeenv`, which downloads Node on first run, and then fetches the pyright npm package. Neither is hashed in `uv.lock` or held by the release-age gate. Accepted: dev and CI only, with a read-only CI token and no repo secrets. |
| `pytest` | any (dev) | Tests. |
| `uv_build` | `>=0.9,<1` (build) | Build backend for the `skill-compose` console script. |

## Major Upgrades Blocked

None.

## Last upgrade pass (2026-12-01)

5-day gate.

| Package | From | To | Notes |
| --- | --- | --- | --- |
| `ruff` | 0.17.4 | 0.17.6 | |
| `packaging` | 26.3 | 26.4 | transitive, via pytest |
| `actions/checkout` | v4 | v7.0.1 (SHA) | Majors crossed: node 24 runtime, credentials in a separate file, fork checkout blocked for `pull_request_target`. None apply here. |
| `astral-sh/setup-uv` | v6 | v10.4.0 (SHA), uv `0.13.10` | Majors crossed: node 24, removed `server-url` and old manifest inputs, cache pruning off by default, cache off for untrusted events. None apply here. |

**Majors landed:** the two action pins above.

**Skipped this round:** none. Nothing newer sits inside the gate (`uv lock --upgrade --dry-run` without the gate showed the same two moves).

**Nested refresh:** `uv lock --upgrade` moved `ruff` and `packaging`. **Security:** no advisory scan for Python yet (no `pip-audit` installed).

**LLM models:** none pinned in code. The default agent model is the alias `sonnet` (`services/compose.py`), which follows the newest Sonnet.

**Still outdated after this pass:** none.

**Tested:** `bin/gate` exit 0: ruff clean, pyright 0 errors, pytest 88 passed. `uv build` exit 0 with `uv_build` 0.13.10.

## Upgrade history

One line per pass, newest first.

- **2026-12-01**: `ruff` 0.17.6, `packaging` 26.4, actions pinned by SHA (`checkout` v7.0.1, `setup-uv` v10.4.0), uv 0.13.10 in CI
- **2026-11-13**: first recorded pass, `ruff` 0.17.4
