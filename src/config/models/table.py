from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml


@dataclass
class GrantEntry:
    """
    A single Lake Formation permission grant from table.yaml.

    Fields:
        principal_arn:  IAM role/user ARN (same-account or cross-account).
        select:         Grant SELECT (data read) permission.
        describe:       Grant DESCRIBE (schema read) permission.
    """

    principal_arn: str
    select: bool = False
    describe: bool = False

    def __post_init__(self) -> None:
        if not re.match(r"^arn:aws[^:]*:iam::\d{12}:(role|user)/.+$", self.principal_arn):
            raise ValueError(
                f"Invalid principal_arn '{self.principal_arn}'. "
                "Must be an IAM role or user ARN."
            )
        if not self.select and not self.describe:
            raise ValueError(
                f"Grant for '{self.principal_arn}' must have at least one of select/describe set to true."
            )

    def lf_permissions(self) -> list[str]:
        perms: list[str] = []
        if self.select:
            perms.append("SELECT")
        if self.describe:
            perms.append("DESCRIBE")
        return perms


@dataclass
class TableGovernanceBundle:
    """
    Combines the DDL and grants for a single Glue table.

    Discovered by walking:
      catalog/{env}/{project}/{region}/datalake/{database}/{table}/
    """

    region: str
    database_name: str
    table_name: str
    source_dir: Path
    ddl_path: Optional[Path] = None
    ddl_text: Optional[str] = None
    grants: List[GrantEntry] = field(default_factory=list)
    source_account_id: Optional[str] = None

    def has_ddl(self) -> bool:
        return self.ddl_text is not None

    def has_grants(self) -> bool:
        return len(self.grants) > 0

    def s3_locations(self) -> list[str]:
        """Extract LOCATION values from the DDL text."""
        if not self.ddl_text:
            return []
        return re.findall(r"LOCATION\s+'(s3://[^']+)'", self.ddl_text, re.IGNORECASE)

    def validate(self, stack_region: str, lake_account_id: str | None) -> None:
        if self.region != stack_region:
            raise ValueError(
                f"Table {self.database_name}.{self.table_name}: "
                f"config region '{self.region}' does not match stack region '{stack_region}'."
            )
        if lake_account_id:
            for grant in self.grants:
                arn_account = grant.principal_arn.split(":")[4]
                if arn_account == lake_account_id:
                    pass  # same-account grant — always valid
                # cross-account grants are also valid; no restriction needed


def load_grants_from_yaml(yaml_path: Path) -> list[GrantEntry]:
    """Parse a table.yaml file and return a list of GrantEntry objects."""
    with yaml_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    grants_raw = data.get("grants", [])
    if not isinstance(grants_raw, list):
        raise ValueError(f"'grants' in {yaml_path} must be a list.")
    return [
        GrantEntry(
            principal_arn=g["principal_arn"],
            select=bool(g.get("select", False)),
            describe=bool(g.get("describe", False)),
        )
        for g in grants_raw
    ]


def load_source_account_from_yaml(yaml_path: Path) -> str | None:
    """Return the optional source_account_id from a table.yaml file."""
    with yaml_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    raw = data.get("source_account_id")
    if raw is None:
        return None
    value = str(raw).strip()
    if not value.isdigit() or len(value) != 12:
        raise ValueError(
            f"'source_account_id' in {yaml_path} must be a 12-digit AWS account ID, got '{value}'."
        )
    return value
