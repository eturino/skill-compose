# Security

## Report a vulnerability

Report it in private: open the repository's **Security** tab on GitHub and choose **Report a vulnerability**. Do not open a public issue for it.

Say what you ran, what happened, and what you expected. A small recipe or upstream repo that shows the problem helps most.

## What counts

skill-compose reads upstream repos and agent replies it does not trust. These are vulnerabilities:

- An upstream repo or an agent reply writes outside the skill folder, or writes `compose.toml`, `.git` or a dot-file.
- A recipe from outside the catalog is used without `--trust-recipe`.
- Upstream text makes the tool run a command, or hides a change from `diff` in a terminal.
- The agent started by the built-in `claude` runner gets a tool.

A `--runner` script owns its agent's isolation, so a tool that such a script hands to its agent is not a skill-compose vulnerability.

## Supported versions

Only the latest tagged version gets fixes.
