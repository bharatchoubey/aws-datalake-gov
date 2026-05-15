from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BaseConfig:
    """
    Root configuration shared by every service config.

    Subclasses must call super().validate() before their own checks
    so that project, environment, and region are always guaranteed present.

    Fields:
        project:     Short project identifier; included in every stack/construct ID.
        environment: Deployment environment (e.g. 'dev', 'staging', 'prod').
        region:      AWS region for the stack (e.g. 'us-east-1').
    """

    project: str
    environment: str
    region: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not self.project or not isinstance(self.project, str):
            raise ValueError("'project' must be a non-empty string.")
        if not self.environment or not isinstance(self.environment, str):
            raise ValueError("'environment' must be a non-empty string.")
        if not self.region or not isinstance(self.region, str):
            raise ValueError("'region' must be a non-empty string.")
