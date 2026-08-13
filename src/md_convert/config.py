"""Config loading: config.toml del progetto + override per macchina in ~/.config."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
USER_CONFIG = Path("~/.config/md-convert/config.toml").expanduser()


def _expand(p: str) -> Path:
    return Path(os.path.expandvars(p)).expanduser()


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@dataclass
class Paths:
    out_dir: Path
    vault_path: Path
    vault_folder: str

    @property
    def vault_inbox(self) -> Path:
        return self.vault_path / self.vault_folder


@dataclass
class LLMConfig:
    enabled: bool
    base_url: str
    text_model: str
    vision_model: str
    hard_model: str
    timeout_s: int
    max_retries: int
    api_key: str | None = None

    @property
    def usable(self) -> bool:
        return self.enabled and bool(self.api_key)


@dataclass
class Settings:
    paths: Paths
    llm: LLMConfig
    state_db: Path
    ocr: dict[str, Any] = field(default_factory=dict)
    images: dict[str, Any] = field(default_factory=dict)
    slides: dict[str, Any] = field(default_factory=dict)
    audio: dict[str, Any] = field(default_factory=dict)
    markdown: dict[str, Any] = field(default_factory=dict)
    enrich: dict[str, Any] = field(default_factory=dict)
    watch: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def watch_folder(self) -> Path:
        return _expand(self.watch.get("folder", "~/md-convert-inbox"))


def load_settings(config_path: Path | None = None) -> Settings:
    for env_file in (PROJECT_ROOT / ".env", Path("~/.config/md-convert/.env").expanduser()):
        if env_file.exists():
            load_dotenv(env_file, override=False)

    data: dict[str, Any] = {}
    for candidate in (config_path or PROJECT_ROOT / "config.toml", USER_CONFIG):
        if candidate and candidate.exists():
            data = _merge(data, tomllib.loads(candidate.read_text()))

    p, l = data.get("paths", {}), data.get("llm", {})
    return Settings(
        paths=Paths(
            out_dir=_expand(p.get("out_dir", "~/Documents/md-convert/out")),
            vault_path=_expand(p.get("vault_path", "~/Obsidian")),
            vault_folder=p.get("vault_folder", "01 - Inbox"),
        ),
        llm=LLMConfig(
            enabled=l.get("enabled", True),
            base_url=l.get("base_url", "https://openrouter.ai/api/v1"),
            text_model=l.get("text_model", "google/gemini-2.5-flash"),
            vision_model=l.get("vision_model", "google/gemini-2.5-flash"),
            hard_model=l.get("hard_model", "anthropic/claude-sonnet-4.5"),
            timeout_s=l.get("timeout_s", 180),
            max_retries=l.get("max_retries", 3),
            api_key=os.getenv("OPENROUTER_API_KEY") or None,
        ),
        state_db=_expand(data.get("state", {}).get("db_path", "~/.local/state/md-convert/state.db")),
        ocr=data.get("ocr", {}),
        images=data.get("images", {}),
        slides=data.get("slides", {}),
        audio=data.get("audio", {}),
        markdown=data.get("markdown", {}),
        enrich=data.get("enrich", {}),
        watch=data.get("watch", {}),
        raw=data,
    )
