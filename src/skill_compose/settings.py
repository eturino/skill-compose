import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    agents_home: Path
    cache_dir: Path

    @property
    def catalog(self) -> Path:
        return self.agents_home / "skill-compose.toml"

    @property
    def custom_skills(self) -> Path:
        return self.agents_home / "custom-skills"

    @property
    def installed_skills(self) -> Path:
        return self.agents_home / "skills"

    @property
    def skill_lock(self) -> Path:
        return self.agents_home / ".skill-lock.json"


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    home = Path.home()
    return Settings(
        agents_home=Path(env.get("SKILL_COMPOSE_AGENTS_HOME", home / ".agents")),
        cache_dir=Path(env.get("SKILL_COMPOSE_CACHE", home / ".cache" / "skill-compose")),
    )
