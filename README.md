# skill-compose

![A small creature paints its own skill at an easel, taking the mountain from skill A and the tower from skill B and adding a balloon of its own, with threads pinned to each original](docs/illustrations/02-compose-from-sources.png)

## What it is

skill-compose is a command line tool for building your own agent skill out of other people's skills. You pick what you like from one or several source skills, add your own parts, and the tool keeps track of how each source changes over time.

An agent skill is a folder with a `SKILL.md` and maybe a few more files. People share skills in git repos. You often like part of one skill and part of another, and want a skill of your own that takes both and adds something they lack. A plain fork is the simplest case: one source, edited by you.

## The problem

Once you copy from a skill, the original keeps moving. Its author fixes a bug or adds a step. Your skill does not get the change, and nothing tells you. With two or three sources, the drift is harder still to see. After a few months your skill is behind on all of them, and you no longer remember what you changed on purpose and what is just old.

Merging by hand is also hard. A skill is prose, not code, so a three-way merge of two edited paragraphs rarely works.

skill-compose records which sources your skill takes from, what it takes from each, and the exact version you last took. It tells you when any source moved, shows you the change, and lets an agent fold the change into your skill. You review the result and decide. Nothing reaches your skill until you take it.

## Who it is for

- You keep a few forked or locally edited skills in git, for yourself or a small team.
- You build some skills from parts of others, and want to know when any part changes.
- You are happy to read a diff and run a command once a week.

## When not to use it

- You use a skill as it is, with no edits. A skill installer (`npx skills`, `gh skill`) already updates it for you.
- You do not want an agent to edit your skill text. The update step needs one: the `claude` CLI, or any agent behind a `--runner` script.
- The source is not in a git repo you can clone.
- You want changes to land with no review. skill-compose never applies or pins anything by itself.

## Core concepts

| Term | Meaning |
|---|---|
| Skill folder | The folder you own and edit. It holds `SKILL.md`, its other files, and the recipe. |
| Recipe | `compose.toml` inside the skill folder. It lists the sources, a brief and past feedback. |
| Source | One upstream skill: a git `repo`, a `ref` (branch or tag), and a `path` inside the repo. |
| Role | A free-text note on what a source gives the skill, for example `base` or `testing rules`. The agent reads it. |
| Pin | The `tree-sha` of a source: the git hash of its folder at the version you last took. If the folder changes upstream, its hash changes. |
| Brief | A few sentences on what your skill is for and how it differs from its sources. The agent follows it on every draft. |
| Feedback | Notes you gave on past drafts. They stay in the recipe and bind every later draft. |
| Catalog | `~/.agents/skill-compose.toml`, the list of skill folders the tool looks after. Commands with no skill name run over all of them. |
| Draft | Your skill folder after an agent has written to it. It is plain files in your working tree, so `git diff` shows it. |
| Verdict | What an agent says about one upstream change: `adopt` (take all), `skip` (take none) or `partial` (take the part the reason names). Verdicts are cached. |

A plain fork is a skill with one source. A skill built from several skills has several sources.

## Install

You need `git`, [uv](https://docs.astral.sh/uv/), and an agent: the `claude` CLI (Claude Code, tested with 2.1.333), or any agent behind a `--runner` script. A uv that accepts `exclude-newer = "5 days"` in `pyproject.toml` is required (0.13.10 works).

```sh
uv tool install git+https://github.com/eturino/skill-compose@v0.0.1
skill-compose --version
```

From a checkout, `bin/skill-compose <command>` runs the same CLI without installing it.

### Where it keeps things

| Path | What |
|---|---|
| `~/.agents/skill-compose.toml` | The catalog |
| `~/.agents/custom-skills/` | Where `adopt` copies an `npx skills` install, so you can edit it. Your other skill folders can live anywhere. |
| `~/.agents/skills/`, `~/.agents/.skill-lock.json` | Read by `adopt`: this is where `npx skills` installs skills and records their source |
| `~/.cache/skill-compose/` | Upstream clones, cached verdicts, and the upstream version each skill was last shown |

`SKILL_COMPOSE_AGENTS_HOME` replaces `~/.agents` and `SKILL_COMPOSE_CACHE` replaces the cache folder. Point both at a temp folder for a trial run away from your real skills:

```sh
T=$(mktemp -d)
export SKILL_COMPOSE_AGENTS_HOME=$T/agents SKILL_COMPOSE_CACHE=$T/cache
```

## The usual round

```mermaid
flowchart LR
  S["status:<br/>did a source move?"] -->|changed| D["diff:<br/>read the change"]
  S -->|all current| Done(["nothing to do"])
  D --> E["eval:<br/>agent gives a verdict"]
  E -->|adopt or partial| U["compose --update:<br/>agent edits the draft"]
  E -->|skip| A
  U --> R["git diff:<br/>you review the draft"]
  R -->|not right| F["compose --feedback:<br/>agent revises"]
  F --> R
  R -->|good| A["accept:<br/>pin the new version"]
  A --> C(["commit the skill folder"])
```

1. `skill-compose status` checks every source in the catalog. Each one is `current`, `changed`, `gone` or `unpinned`.
2. `skill-compose diff my-skill` prints what changed upstream since your pin.
3. `skill-compose eval my-skill` asks an agent whether your skill should take the change, given your brief and your draft.
4. `skill-compose compose my-skill --update` asks the agent to fold the adopted changes into your files. It pins nothing.
5. You review the draft in the repo that holds the skill. The `new files:` line names every file the agent created, and `git status --ignored` shows them too, even under a path the repo ignores. Then read `git diff`. A new file deserves the closest look. If the draft is wrong, run `compose my-skill --feedback "keep the old step 3"`. The note is saved in the recipe.
6. `skill-compose accept my-skill` moves the pin to the upstream version that `diff`, `eval` or `compose` last showed. Do this also after a `skip`, so the same change stops showing up. If upstream moved again since then, `accept` refuses and names both versions: run `diff` or `eval` again.
7. Commit the skill folder with its `compose.toml`.

## Bring a skill under skill-compose

- A fork with `forked-from` and `fork-base-tree` in its frontmatter, or a `gh skill` install: `skill-compose adopt <folder>`.
- An `npx skills` install: `skill-compose adopt <name>` copies it to `~/.agents/custom-skills/` and prints the command that removes the original install. It does not run it.
- A new skill built from others: create the folder, write `compose.toml` by hand with a brief and no `tree-sha`, then run `skill-compose compose <folder> --trust-recipe`.

### Skill conventions in the prompts

Every draft follows one fixed set of skill rules (`SKILL_RULES` in `src/skill_compose/services/prompts.py`): the `description` is a trigger that starts "Use when" and stays under 200 characters, `metadata.summary` says what the skill does, and the skill gets trigger and negative eval folders under `evals/`. A draft of your skill will be reshaped to match, and `--with-reviewer` rejects drafts that do not. Making these rules optional is in the [backlog](BACKLOG.md).

## Commands

| Command | What it does |
|---|---|
| `adopt <folder or name>` | Writes `compose.toml` for an existing skill and adds it to the catalog. See "Bring a skill under skill-compose" |
| `status [skill] [--json]` | Lists each source as `current`, `changed`, `gone` or `unpinned`. No skill means the whole catalog |
| `diff <skill>` | Shows what changed upstream since the pin |
| `eval [skill] [--json] [--model M]` | An agent gives each change a verdict: adopt, skip or partial. Cached by content hash |
| `compose <skill> [--model M]` | Full draft from the brief and the pinned sources. A hand edit the brief does not explain is lost |
| `compose <skill> --feedback "note"` | Revises the current draft and records the note in the recipe |
| `compose [skill] --update` | Folds adopted changes into the draft. Pins nothing |
| `... --trust-recipe` | On `status`, `diff`, `eval`, `accept` and `compose`: adds a folder outside the catalog after you check the repos its recipe clones. Without it such a folder is refused |
| `compose ... --with-reviewer` | Adds a reviewer, at most 3 rounds. At the limit it prints the open points and leaves the draft |
| `accept <skill>` | Re-pins the sources to upstream, also after a skip. Refuses a version no `diff`, `eval` or `compose` showed |
| `eval ... --runner S`, `compose ... --runner S` | Calls the script `S` instead of `claude`, for Codex, Gemini, the API or anything else |

Exit codes: 0 clean, 1 findings, 2 usage or tool error. Data goes to stdout and messages to stderr. A run over the whole catalog prints one error line per broken skill (a deleted folder, an unreachable repo), carries on with the rest and exits 2.

### Another agent

`--runner <script>` replaces `claude -p`. The script must be executable. It gets the model as its one argument, reads the prompt on stdin, and prints the agent's reply on stdout. A non-zero exit fails the command with the script's stderr. Give the agent no tools, not even read-only file access: the prompt carries untrusted upstream text.

Cached verdicts do not record the runner, so an `eval` already answered by `claude` is not asked again.

## Files

`<skill>/compose.toml` is the recipe, one per skill:

```toml
brief = "What this skill is for and how it differs from its sources"
feedback = []

[[source]]
repo = "https://github.com/mattpocock/skills.git"
ref = "main"
path = "skills/engineering/code-review"
tree-sha = "a8ef561571acbb611de8ff19ba6da75b197c63a8"
role = "base"
```

To start a new composite, write the folder and this file by hand, leave out `tree-sha`, and run `compose <folder> --trust-recipe`.

`~/.agents/skill-compose.toml` is the catalog: `skills`, a list of folders, and an optional `model`. Adding a skill adds one entry to `skills`, as `~/...` when the folder is under your home, and leaves the rest of the file as you wrote it. Clones, cached verdicts and the last version shown per source live in `~/.cache/skill-compose/`.

## Safety

- Upstream text and agent replies are untrusted. The agent runs with no tools and only returns text. In a terminal, `diff`, `eval` and `compose` show their control characters as `^[`.
- A recipe chooses what git clones and what the agent is told, so only folders in the catalog are trusted. A folder outside it, such as a skill someone else published with its own `compose.toml`, is refused with the repos its recipe would clone. Check them, then pass `--trust-recipe` to add the folder to the catalog.
- Dot-files and dot-folders in a skill folder (`.env`, `.venv`) never go into a prompt. Every other text file there does, git-ignored ones too (`credentials.json`, `node_modules/`), and it reaches whatever agent a `--runner` script calls. Keep secrets out of a skill folder.
- The tool writes only files inside the skill folder. From agent output it never writes `compose.toml`, a dot-file or dot-folder, a name with control characters, or a short name such as `GIT~1`, and it never deletes a file.
- Nothing is pinned before `accept`.

## Develop

`bin/gate` runs ruff, the format check, pyright and pytest. Design: [`docs/DESIGN.md`](docs/DESIGN.md). Deferred work: [`BACKLOG.md`](BACKLOG.md).

## License

MIT, see [`LICENSE`](LICENSE).
