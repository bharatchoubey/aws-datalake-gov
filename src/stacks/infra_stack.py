from __future__ import annotations

import aws_cdk as cdk
from constructs import Construct

from config.models.datalake import DatalakeConfig
from config.models.table import TableGovernanceBundle
from logger import get_logger
from services.governance.construct_sync import GovernanceSyncConstruct
from services.lakeformation.construct_infra import LFInfraConstruct
from stacks.base import BaseServiceStack

log = get_logger(__name__)


class LakeFormationInfraStack(BaseServiceStack):
    """
    One-time foundation stack for the datalake governance project.

    Deployed first (and rarely thereafter). Owns:
      - Athena workgroup for DDL execution
      - IAM role for Lake Formation cross-account S3 access
      - Lake Formation data lake admin settings
      - Lake Formation S3 location registrations (one per DDL LOCATION)
      - governance_sync Lambda + execution role

    Stack ID: {project}-{environment}-infra-stack
    e.g.      datalake-gov-dev-infra-stack
    """

    def __init__(
        self,
        scope: Construct,
        config: DatalakeConfig,
        bundles: list[TableGovernanceBundle],
        **kwargs,
    ) -> None:
        self._bundles = bundles
        super().__init__(scope, "infra", config, **kwargs)

    def _build(self) -> None:
        config: DatalakeConfig = self._config  # type: ignore[assignment]

        lf_infra = LFInfraConstruct(
            self,
            "LFInfra",
            config=config,
            bundles=self._bundles,
        )

        GovernanceSyncConstruct(
            self,
            "GovernanceSync",
            config=config,
        )

        cdk.CfnOutput(self, "AthenaWorkgroup", value=config.athena_workgroup)
        cdk.CfnOutput(self, "AthenaOutputS3", value=config.athena_output_s3)
        cdk.CfnOutput(self, "LFS3RoleArn", value=lf_infra.lf_s3_role.role_arn)

        log.info(
            "LakeFormationInfraStack built: bundles=%d",
            len(self._bundles),
        )
