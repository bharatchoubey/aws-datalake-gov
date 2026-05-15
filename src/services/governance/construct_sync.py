from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    Duration,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_s3 as s3,
)
from constructs import Construct

from config.models.datalake import DatalakeConfig
from logger import get_logger

log = get_logger(__name__)

_LAMBDA_DIR = Path(__file__).resolve().parents[3] / "lambda" / "governance_sync"


class GovernanceSyncConstruct(Construct):
    """
    Deploys the governance_sync Lambda function and its IAM execution role.

    The Lambda is invoked by CI (aws lambda invoke) after every merge that
    changes any table.yaml file. It reconciles desired Lake Formation
    permissions (parsed from S3 configs bucket) against actual permissions
    (lakeformation:ListPermissions) and calls Grant/RevokePermissions to sync.

    This construct is intentionally NOT a CDK custom resource — it is a
    standalone Lambda deployed once by the InfraStack and invoked by CI.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: DatalakeConfig,
    ) -> None:
        super().__init__(scope, construct_id)

        # ── Execution role ────────────────────────────────────────────────────
        role = iam.Role(
            self,
            "ExecutionRole",
            role_name=f"GovernanceSyncLambdaRole-{config.environment}",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name(
                    "service-role/AWSLambdaBasicExecutionRole"
                )
            ],
            description="Execution role for the governance_sync Lambda",
        )

        # Lake Formation permissions management
        role.add_to_policy(
            iam.PolicyStatement(
                sid="LakeFormationPermissions",
                actions=[
                    "lakeformation:GrantPermissions",
                    "lakeformation:RevokePermissions",
                    "lakeformation:ListPermissions",
                    "lakeformation:BatchGrantPermissions",
                    "lakeformation:BatchRevokePermissions",
                ],
                resources=["*"],
            )
        )

        # Glue — needed to validate that tables exist before granting permissions
        role.add_to_policy(
            iam.PolicyStatement(
                sid="GlueReadAccess",
                actions=["glue:GetDatabase", "glue:GetTable", "glue:GetDatabases", "glue:GetTables"],
                resources=["*"],
            )
        )

        # Read table.yaml files from S3 catalog bucket
        catalog_bucket = s3.Bucket.from_bucket_name(
            self, "CatalogBucket", config.catalog_s3_bucket
        )
        catalog_bucket.grant_read(role)

        # ── Lambda function ───────────────────────────────────────────────────
        self._fn = lambda_.Function(
            self,
            "Function",
            function_name=f"datalake-gov-governance-sync-{config.environment}",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_asset(str(_LAMBDA_DIR)),
            timeout=Duration.minutes(5),
            memory_size=256,
            role=role,
            environment={
                "CATALOG_S3_BUCKET": config.catalog_s3_bucket,
                "ENVIRONMENT": config.environment,
                "PROJECT": config.project,
                "REGION": config.region,
            },
            description=(
                f"Reconciles Lake Formation permissions from table.yaml "
                f"catalog ({config.environment})"
            ),
        )

        cdk.CfnOutput(
            scope,
            "GovernanceSyncFunctionName",
            value=self._fn.function_name,
            description="Invoke this Lambda after merging table.yaml changes",
        )

        log.info(
            "GovernanceSyncConstruct: function=%s catalog_bucket=%s",
            self._fn.function_name,
            config.catalog_s3_bucket,
        )

    @property
    def function(self) -> lambda_.Function:
        return self._fn
