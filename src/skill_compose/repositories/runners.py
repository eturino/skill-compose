import subprocess
from pathlib import Path

from skill_compose.domain import ToolError

TIMEOUT_SECONDS = 900


class ClaudeRunner:
    def __init__(self, binary: str = "claude") -> None:
        self._binary = binary

    def run(self, prompt: str, model: str) -> str:
        # No tools and no customizations: upstream text in the prompt is untrusted, so the agent
        # can only return text, and the service validates that before writing anything. The MCP
        # and slash-command flags repeat part of --safe-mode, in case its meaning changes.
        command = [
            self._binary,
            "-p",
            "--model",
            model,
            "--tools",
            "",
            "--safe-mode",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--output-format",
            "text",
        ]
        return _run(command, prompt)


class ScriptRunner:
    """Any agent behind a script: the model as its one argument, prompt on stdin, reply on stdout.

    The script owns the agent's isolation. It must give the agent no tools, because the prompt
    carries untrusted upstream text.
    """

    def __init__(self, script: Path) -> None:
        # Path("./agent.sh") prints as "agent.sh", which subprocess would look up on PATH.
        self._script = script.absolute()

    def run(self, prompt: str, model: str) -> str:
        return _run([str(self._script), model], prompt)


def _run(command: list[str], prompt: str) -> str:
    name = Path(command[0]).name
    try:
        result = subprocess.run(
            command,
            input=prompt,
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as error:
        raise ToolError(f"{name} failed: {error}") from error
    if result.returncode != 0:
        raise ToolError(f"{name} failed: {result.stderr.strip()}")
    return result.stdout
