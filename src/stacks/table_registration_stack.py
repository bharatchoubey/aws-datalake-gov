from __future__ import annotations

import hashlib
import re

import aws_cdk as cdk
from constructs import Construct

from config.models.datalake import DatalakeConfig
from config.models.table import TableGovernanceBundle
from logger import get_logger
from services.lakeformation.construct_ddl import GlueDdlAthenaConstruct
from stacks.base import BaseServiceStack

log = get_logger(__name__)


def _stable_id(*parts: str) -> str:
    """
    Build a short, stable, CDK-safe construct ID from arbitrary string parts.
    Combines a truncated alphanumeric prefix with a hash suffix to avoid
    collisions while keeping the ID readable.
    """
    joined = "|".join(parts)
    h = hashlib.sha256(joined.encode()).hexdigest()[:10]
    prefix = re.sub(r"[^A-Za-z0-9]", "", "".join(parts))[:16]
    return prefix + h


class TableRegistrationStack(BaseServiceStack):
    """
    Config-driven stack that creates/updates Glue tables via Athena DDL.

    Deployed whenever any table.ddl file changes. For each bundle with a
    DDL file it creates a GlueDdlAthenaConstruct which uses a CDK custom
    resource to run CREATE EXTERNAL TABLE ... via Athena on deploy.

    Stack ID: {project}-{environment}-tables-stack
    e.g.      datalake-gov-dev-tables-stack
    """

    def __init__(
        self,
        scope: Construct,
        config: DatalakeConfig,
        bundles: list[TableGovernanceBundle],
        **kwargs,
    ) -> None:
        self._bundles = bundles
        super().__init__(scope, "tables", config, **kwargs)

    def _build(self) -> None:
        config: DatalakeConfig = self._config  # type: ignore[assignment]

        ddl_bundles = [b for b in self._bundles if b.has_ddl()]
        log.info(
            "TableRegistrationStack: %d DDL bundle(s) to register",
            len(ddl_bundles),
        )

        for bundle in ddl_bundles:
            sid = _stable_id(bundle.database_name, bundle.table_name, bundle.region)
            GlueDdlAthenaConstruct(
                self,
                f"Ddl{sid}",
                bundle=bundle,
                athena_output_s3=config.athena_output_s3,
                athena_workgroup=config.athena_workgroup,
            )
            log.debug(
                "Registered DDL construct: %s.%s",
                bundle.database_name,
                bundle.table_name,
            )

        cdk.CfnOutput(
            self,
            "RegisteredTableCount",
            value=str(len(ddl_bundles)),
            description="Number of Glue tables registered in this deploy",
        )
