# Dependency State

Last reviewed: 2026-12-20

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

## Last upgrade pass (2026-12-20)

Base `7a666d7` (origin/main), 5-day gate, local branch `chore/deps-upgrade` (manual pass, no PR).

| Package | From | To | Notes |
| --- | --- | --- | --- |
| `ruff` | 0.17.6 | 0.17.7 | 0.17.8 (2026-12-17) is inside the gate. |
| uv (CI `setup-uv` `version:`) | 0.13.10 | 0.13.15 | 0.14.0 (2026-12-17) is inside the gate. Local Homebrew uv is already 0.14.0; the next pass moves CI to it. |
| `astral-sh/setup-uv` | v10.4.0 | v10.4.2 (SHA) | Patch releases: known checksums, mirror-setting fix. |

**Majors landed:** none. Python: `.python-version` names `3.15`, which floats to 3.15.3, the newest release. The CI matrix floor stays 3.12 (`requires-python`).

**Skipped this round:**

| Package | Wanted | Reason |
| --- | --- | --- |
| `ruff` | 0.17.8 | Published 2026-12-17, inside the gate until 2026-12-22. |
| uv | 0.14.0 | Published 2026-12-17, inside the gate until 2026-12-22. |
| `uv_build` | 0.14.0 | Same date; resolves at build time inside `>=0.9,<1`. |

**Nested refresh:** `uv lock --upgrade` moved `ruff` only. **Security:** no advisory scan for Python yet (no `pip-audit` installed).

**LLM models:** none pinned in code. The default agent model is the alias `sonnet` (`services/compose.py`), which follows the newest Sonnet.

**Still outdated after this pass:** `ruff` 0.17.8 and uv 0.14.0 (inside the gate).

**Tested:** `bin/gate` exit 0: ruff "All checks passed!", "23 files already formatted", pyright "0 errors, 0 warnings, 0 informations", pytest "141 passed". `uv build` exit 0 with uv 0.13.15. CI not run (no push).

## Upgrade history

One line per pass, newest first.

- **2026-12-20**: `ruff` 0.17.7, uv 0.13.15 in CI, `setup-uv` v10.4.2
- **2026-12-01**: `ruff` 0.17.6, `packaging` 26.4, actions pinned by SHA (`checkout` v7.0.1, `setup-uv` v10.4.0), uv 0.13.10 in CI
- **2026-11-13**: first recorded pass, `ruff` 0.17.4
