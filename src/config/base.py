from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class BaseConfigLoader(ABC):
    """Abstract base for configuration loaders."""

    @abstractmethod
    def load(self, service: str, env: str, project: str, region: str): ...

    @abstractmethod
    def _read_file(self, path: str) -> dict: ...

    @abstractmethod
    def _validate(self, data: dict) -> None: ...
