from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    aws_athena as athena,
    aws_iam as iam,
    aws_lakeformation as lakeformation,
)
from constructs import Construct

from config.models.datalake import DatalakeConfig
from config.models.table import TableGovernanceBundle
from logger import get_logger

log = get_logger(__name__)


def _s3_bucket_from_uri(uri: str) -> str:
    """Extract the bucket name from an s3://bucket/... URI."""
    return uri.replace("s3://", "").split("/")[0]


def _unique_s3_locations(bundles: list[TableGovernanceBundle]) -> list[str]:
    """
    Collect unique S3 bucket+prefix locations across all DDL bundles.
    Returns a deduplicated list of s3:// location strings.
    """
    seen: set[str] = set()
    locations: list[str] = []
    for bundle in bundles:
        for loc in bundle.s3_locations():
            if loc not in seen:
                seen.add(loc)
                locations.append(loc)
    return locations


class LFInfraConstruct(Construct):
    """
    Creates the one-time Lake Formation foundation resources:

    - Athena workgroup for DDL execution
    - IAM role trusted by Lake Formation to read cross-account S3 buckets
    - lakeformation.CfnDataLakeSettings — registers CDK deploy role as LF admin
    - lakeformation.CfnResource — one per unique S3 location in all DDL files

    These resources are stable and deployed once via LakeFormationInfraStack.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: DatalakeConfig,
        bundles: list[TableGovernanceBundle],
    ) -> None:
        super().__init__(scope, construct_id)

        stack = cdk.Stack.of(self)

        # ── Athena workgroup ──────────────────────────────────────────────────
        self._workgroup = athena.CfnWorkGroup(
            self,
            "DdlWorkgroup",
            name=config.athena_workgroup,
            description=f"Dedicated workgroup for datalake-gov DDL execution ({config.environment})",
            state="ENABLED",
            work_group_configuration=athena.CfnWorkGroup.WorkGroupConfigurationProperty(
                result_configuration=athena.CfnWorkGroup.ResultConfigurationProperty(
                    output_location=config.athena_output_s3,
                ),
                enforce_work_group_configuration=True,
                publish_cloud_watch_metrics_enabled=True,
            ),
        )

        # ── IAM role for Lake Formation to access S3 ─────────────────────────
        self._lf_s3_role = iam.Role(
            self,
            "LakeFormationS3AccessRole",
            role_name=f"LakeFormationS3AccessRole-{config.environment}",
            assumed_by=iam.ServicePrincipal("lakeformation.amazonaws.com"),
            description="Allows Lake Formation to read data from registered S3 locations",
        )

        s3_locations = _unique_s3_locations(bundles)
        if s3_locations:
            bucket_arns = list({
                f"arn:aws:s3:::{_s3_bucket_from_uri(loc)}" for loc in s3_locations
            })
            object_arns = [
                f"arn:aws:s3:::{_s3_bucket_from_uri(loc)}/*" for loc in s3_locations
            ]
            self._lf_s3_role.add_to_policy(
                iam.PolicyStatement(
                    sid="LFReadS3Objects",
                    actions=["s3:GetObject", "s3:GetObjectVersion"],
                    resources=object_arns,
                )
            )
            self._lf_s3_role.add_to_policy(
                iam.PolicyStatement(
                    sid="LFListS3Buckets",
                    actions=["s3:ListBucket", "s3:GetBucketLocation"],
                    resources=bucket_arns,
                )
            )
            log.info(
                "LFInfraConstruct: granting S3 access for %d location(s)",
                len(s3_locations),
            )

        # ── LF data lake admin settings ───────────────────────────────────────
        lakeformation.CfnDataLakeSettings(
            self,
            "DataLakeSettings",
            admins=[
                lakeformation.CfnDataLakeSettings.DataLakePrincipalProperty(
                    data_lake_principal_identifier=stack.format_arn(
                        service="iam",
                        resource="role",
                        resource_name="cdk-hnb659fds-cfn-exec-role-*",
                        region="",
                    )
                ),
            ],
        )

        # ── Register each unique S3 location with Lake Formation ──────────────
        for i, loc in enumerate(s3_locations):
            # Ensure the URI ends with /
            normalized = loc if loc.endswith("/") else loc + "/"
            lakeformation.CfnResource(
                self,
                f"LfResource{i}",
                resource_arn=f"arn:aws:s3:::{_s3_bucket_from_uri(normalized)}",
                use_service_linked_role=False,
                role_arn=self._lf_s3_role.role_arn,
            )
            log.debug("Registered LF S3 location: %s", normalized)

        log.info(
            "LFInfraConstruct: workgroup=%s s3_locations=%d",
            config.athena_workgroup,
            len(s3_locations),
        )

    @property
    def lf_s3_role(self) -> iam.Role:
        return self._lf_s3_role

    @property
    def workgroup(self) -> athena.CfnWorkGroup:
        return self._workgroup
