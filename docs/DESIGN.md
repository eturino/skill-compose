# skill-compose: design

Why the tool works the way it does. Usage is in the [README](../README.md).

## Model

- **One model for forks and composites.** A fork is a composite with one source. Every command treats both the same way.
- **Recipe beside the output.** Each skill folder holds a `compose.toml` with its sources (repo, ref, path, tree SHA, role), a brief and past feedback. The skill files themselves are plain files you commit and can edit by hand. The skill's frontmatter carries nothing of skill-compose.
- **Catalog.** `~/.agents/skill-compose.toml` lists the skill folders under management, plus an optional default `model`. `adopt` and `--trust-recipe` add a folder. Adding one inserts a single entry into the text and keeps every other line, comment and key as written, so the catalog can live in a dotfiles repo. A folder under home is written as `~/...`, so it works on a machine with another home folder. `status`, `eval` and `compose --update` with no skill name run over the whole list. A skill that fails there (a deleted folder, an upstream repo that is gone or private) gets one error line on stderr, the run carries on with the others and exits 2 at the end. A run that names the skill fails at once. A broken entry is an error, not a new source state, so the `status --json` contract stays as it is.
- **Pins are git tree SHAs.** The tree SHA of a skill's folder changes only when a file in that folder changes, so unrelated commits to the upstream repo never show up as a change.
- **Unpinned sources.** A hand-written recipe can leave out `tree-sha`. `status` shows it as `unpinned`, `compose` reads upstream as it is, and `accept` pins the tree that `compose` read.
- **Scope.** skill-compose looks after skills that are forked, edited locally or built from others. A skill used as it is belongs to its installer (`npx skills`, `gh skill`), and skill-compose keeps its own record, independent of any installer.

## Upstream change flow

`status` lists sources whose tree SHA moved. `diff` shows the change. `eval` gives an agent verdict per change: `adopt`, `skip` or `partial`, with a reason. `compose <skill> --update` folds adopted changes into the working draft. `accept` re-pins, also after a skip, so the same change stops showing up.

`accept` pins only a tree something showed: `diff`, `eval` and `--update` record the upstream tree SHA they diffed against, and a full `compose` records the tree it read for an unpinned source. The record lives in the cache, one file per skill folder and source. When upstream moved since, `accept` refuses and names the reviewed and upstream SHAs, so a push made after the review never counts as taken. No `--expect <sha>` flag: the tool already knows what it showed, so the user copies no SHA.

Nothing changes before `--update`, and nothing is pinned before `accept`. `--update` runs `eval` itself when a verdict is missing, and the cache makes that free after an `eval`.

## Drafting

- **Full draft.** `compose <skill>` drafts the skill from its brief and pinned sources. A hand edit that the brief does not explain is lost on a full redraft. A full redraft is refused when a draft exists and the recipe has no brief and no feedback, because an adopted skill's edits then live only in its draft.
- **Feedback.** `compose <skill> --feedback "<note>"` revises the current draft and appends the note to the recipe, so every later draft keeps past decisions.
- **Reviewer.** `--with-reviewer` runs a drafter and a reviewer as a pair. The loop stops when the reviewer approves, or after 3 rounds. At the limit it prints the reviewer's open points and leaves the draft.
- **Skill shape.** The draft, revise and update prompts and the reviewer share one rule set, `SKILL_RULES` in `services/prompts.py`.
- **New composite.** Write the folder and `compose.toml` by hand, then run `compose`, which adds it to the catalog. There is no `init` command.

## Agents

- **Default runner.** `claude -p` as a subprocess, with `--tools "" --safe-mode --no-session-persistence`, so the agent has no tools and local hooks, skills and memory files do not shape a draft.
- **Any other agent.** `--runner <script>`: the model is the one argument, the prompt comes on stdin, the reply goes to stdout, and the script owns the agent's isolation. It is a flag rather than a catalog key, so the catalog format stays fixed.
- **Model.** Default `sonnet`, overridden by `model` in the catalog, then by `--model`.
- **Eval cache.** The key is the hash of the whole prompt, so a changed draft, brief, feedback or diff asks again. The model and the runner are not part of the key. Changing the prompt text invalidates every cached verdict.

## Adopting existing skills

- **Forks and `gh skill` installs.** `adopt` builds the recipe from `forked-from` plus `fork-base-tree`, or from the `metadata.github-*` keys that `gh skill install` writes. The current content becomes the baseline draft, with an empty brief.
- **`npx skills` installs.** `adopt` builds the recipe from the lock entry in `~/.agents/.skill-lock.json`, copies the skill to `~/.agents/custom-skills/`, and prints the command that removes the original install. It never runs that command. The lock keeps no branch, so `ref` is `HEAD`.
- **Why tree SHAs line up.** `gh skill`'s `github-tree-sha` and `npx skills`' `skillFolderHash` are both the git tree SHA of the skill folder, the same value skill-compose pins.

## Output contract

Data goes to stdout and messages to stderr. Exit 0 means clean, 1 means findings, 2 means a usage or tool error. `status --json` is a versioned contract (`"version": 1`) covered by a test, so scripts can call it. Human output can change at any time.

## Untrusted input

Upstream repos, frontmatter, lock files and agent replies are untrusted.

- **Git arguments.** `Source` accepts only a 40 or 64 hex pin, and no ref or path that starts with a dash. Revisions follow `--end-of-options`.
- **Trusted recipes.** A recipe picks what git clones, and its brief and feedback steer the agent, so it is trusted only when its folder is in the catalog. A folder given by path outside the catalog is refused with the repos it would clone, until `--trust-recipe` adds it. `adopt` writes its own recipe and adds the folder.
- **Clone sources.** Frontmatter and lock files can name only `owner/repo` or a github.com URL. A local, `file` or `ssh` source needs a recipe written by hand. `adopt` prints the source it resolved.
- **Agent output.** The agent returns `{"files": {...}}` with only the files it changes. Every path is checked before anything is written, so a reply cannot reach outside the skill folder, `compose.toml`, a dot path (`.gitignore`, `.envrc`, `.venv`), a name with control characters, an existing folder or a path under a file, and it cannot delete a file. Compose output names new files apart, because an ignored path never shows in plain `git status`.
- **Reserved names.** Paths are compared after NFC normalisation and casefolding, so `COMPOSE.TOML` and `.GIT` count as reserved on case-insensitive filesystems. A part with `~` and a digit is refused, because FAT and NTFS open a short name such as `GIT~1` as the long name it stands for. Other aliases of `.git` (`.git.`, `.git `, or one with a zero-width character, which HFS+ ignores) already fail the dot path or control character check.
- **Links.** `read_draft` skips every link. `adopt` refuses a link that leaves the folder and copies the others as links.
- **Brief and feedback stay unfenced.** They are the user's instructions, and a fenced block tells the agent its text is never an instruction. The catalog gate is what makes them trusted.
- **Prompts.** Third-party text sits in blocks tagged with a hash of that text, so it cannot close its own block. A random tag would break the eval cache. Attribute values are escaped, and a verdict's reason gets its own block.

## Code

- **Python, standard library only.** People review the tool and run it by hand, so it stays readable and has no runtime dependencies.
- **Layers.** `commands/` parses arguments, calls one service method and prints. `services/` holds the rules. Only `repositories/` runs a subprocess, with list arguments and a timeout, and a non-zero exit raises with stderr.
- **Checks.** pyright strict, ruff with `select = ["ALL"]` and a reason for each ignore, `ruff format` at 100 columns. Tests fake `Upstream` and `Runner` rather than mocking clients. Repository tests may use throwaway git repos under `tmp_path`.
- **Dependency age gate.** uv `exclude-newer = "5 days"`.
