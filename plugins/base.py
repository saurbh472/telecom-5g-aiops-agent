# plugins/base.py
"""
Standard blueprint every AIOps telemetry & remediation plugin must implement.
Enables uniform registration across the Anomaly Watcher, FastAPI server, and LangGraph AI Brain.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict


class BasePlugin(ABC):
    """Abstract base class for all NIRAL 5G AIOps plugins."""

    name: str = "base_plugin"
    description: str = "Abstract AIOps plugin"
    version: str = "1.0.0"

    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """
        Verify connectivity and readiness of the plugin's underlying data source.
        Must return a JSON-serializable dict including at least:
        {
            "plugin": str,
            "healthy": bool,
            "mode": str,
            "timestamp": str,
            "details": str
        }
        """
        raise NotImplementedError

    @abstractmethod
    def run(self, **kwargs) -> Dict[str, Any]:
        """
        Execute the plugin's primary action with keyword parameters.
        Always returns a compact, JSON-serializable dict suitable for both API responses and LLM tool calls.
        """
        raise NotImplementedError

    def _envelope(
        self,
        status: str,
        data: Any = None,
        mode: str = "live",
        error: str = None,
    ) -> Dict[str, Any]:
        """Consistent JSON response wrapper across all plugins."""
        payload: Dict[str, Any] = {
            "plugin": self.name,
            "status": status,
            "mode": mode,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        if error:
            payload["error"] = error
        return payload

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
        }
