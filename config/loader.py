# config/loader.py
"""
YAML Configuration Loader with ${ENV_VAR:default} interpolation.
Loads config.yaml, queries.yaml, apis.yaml, and topology_map.yaml.
"""

import os
import re
from pathlib import Path
from typing import Any, Dict

import yaml

ENV_PATTERN = re.compile(r"\$\{([^}:]+)(?::([^}]*))?\}")
CONFIG_DIR = Path(__file__).resolve().parent


def _resolve_env_vars(value: Any) -> Any:
    """Recursively expand ${VAR:default} placeholders in YAML values."""
    if isinstance(value, str):
        def _replace(match: re.Match) -> str:
            var_name = match.group(1)
            default_val = match.group(2) if match.group(2) is not None else ""
            return os.getenv(var_name, default_val)

        return ENV_PATTERN.sub(_replace, value)

    if isinstance(value, list):
        return [_resolve_env_vars(item) for item in value]

    if isinstance(value, dict):
        return {k: _resolve_env_vars(v) for k, v in value.items()}

    return value


class ConfigLoader:
    """Centralized loader for all platform YAML configuration files."""

    def __init__(self, config_dir: Path = CONFIG_DIR):
        self.config_dir = Path(config_dir)

    def load_yaml(self, filename: str) -> Dict[str, Any]:
        file_path = self.config_dir / filename
        if not file_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {file_path}")

        with open(file_path, "r", encoding="utf-8") as f:
            raw_data = yaml.safe_load(f) or {}

        return _resolve_env_vars(raw_data)

    def load_all(self) -> Dict[str, Any]:
        return {
            "config": self.load_yaml("config.yaml"),
            "queries": self.load_yaml("queries.yaml"),
            "apis": self.load_yaml("apis.yaml"),
            "topology": self.load_yaml("topology_map.yaml"),
        }


def load_config(filename: str = "config.yaml") -> Dict[str, Any]:
    """Convenience helper to load a single YAML config file."""
    return ConfigLoader().load_yaml(filename)


if __name__ == "__main__":
    import json

    loader = ConfigLoader()
    all_cfg = loader.load_all()
    print(json.dumps({
        "status": "ok",
        "loaded_files": list(all_cfg.keys()),
        "app": all_cfg["config"].get("app"),
        "runtime_mode": all_cfg["config"].get("runtime", {}).get("mode"),
        "databases": list(all_cfg["config"].get("databases", {}).keys()),
        "queries_groups": list(all_cfg["queries"].keys()),
        "api_endpoints": list(all_cfg["apis"].get("endpoints", {}).keys()),
        "topology_core_services": list(all_cfg["topology"].get("network_topology", {}).get("core_services", {}).keys()),
    }, indent=2))
