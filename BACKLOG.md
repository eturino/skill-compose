# Backlog

- Agent runners for the Anthropic API, Codex and Gemini: write each as a `--runner` script (README, "Another agent") when one is first needed.

## Configurable skill rules

Every draft follows `SKILL_RULES` in `services/prompts.py`, one author's conventions: a "Use when" description of at most 200 characters, `metadata.summary`, and `evals/<skill>--trigger-1/` and `--neg-1/` folders. A user with other conventions gets them anyway.

- Keep only the generic rule as the default: `SKILL.md` with YAML frontmatter naming the skill.
- Read extra rules from an optional `rules` string in the catalog, so the current set becomes one user's setting.
- The eval cache key is the whole prompt, so the change asks every cached verdict again once.

## Per-agent variants

A skill can need different wording per agent, for example Codex only or Cursor only. Nothing is built for this yet.

- **Create variants with skill-compose.** A variant is a composite: the base skill as a source, plus a brief that says what changes for that agent. Drafting, upstream tracking, `eval` and `accept` already work that way. When the base or its upstream moves, `status` flags every variant built on it.
- **Install them elsewhere.** Picking which variant goes to which agent belongs to the skill installer, not here. Write variants in a `variants/<agent>/` layout so an installer can pick them up.
- **Possible today with no code:** a separate skill folder (`grilling-codex`) whose recipe has the same upstream sources and an agent-specific brief. It tracks upstream changes, but not your own edits to the base skill.
- **Open:** when the base skill lives in a local repo, the pin follows that repo's commits, so an uncommitted edit to the base is invisible to the variant. Also open: several outputs from one recipe, each with its own draft, eval cache and pin.
- **Measuring a variant** (does the Codex wording work better in Codex?) needs a runner for that agent first.
