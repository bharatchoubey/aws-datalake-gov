from __future__ import annotations

import re
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    Duration,
    RemovalPolicy,
    aws_iam as iam,
    aws_lakeformation as lakeformation,
    aws_lambda as lambda_,
    aws_s3_assets as s3_assets,
)
from aws_cdk import custom_resources as cr
from constructs import Construct

from config.models.table import TableGovernanceBundle
from logger import get_logger

log = get_logger(__name__)

_LAMBDA_DIR = Path(__file__).resolve().parents[3] / "lambda" / "athena_ddl_handler"


def _parse_s3_uri(uri: str) -> tuple[str, str]:
    """Return (bucket, prefix) from an s3://bucket/prefix/ URI."""
    if not uri.startswith("s3://"):
        raise ValueError(f"Expected s3:// URI, got: {uri}")
    rest = uri[5:]
    if "/" not in rest:
        return rest, ""
    bucket, prefix = rest.split("/", 1)
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return bucket, prefix


class GlueDdlAthenaConstruct(Construct):
    """
    Packages a table.ddl file and applies it via Athena on create/update.

    On every CDK deploy that touches the DDL asset hash, the custom resource
    Lambda re-runs the DDL statement against the configured Athena workgroup.
    Deletion is a no-op (RemovalPolicy.RETAIN keeps the Glue table).
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        bundle: TableGovernanceBundle,
        athena_output_s3: str,
        athena_workgroup: str,
    ) -> None:
        super().__init__(scope, construct_id)

        assert bundle.ddl_path is not None, "bundle must have a ddl_path"
        asset = s3_assets.Asset(self, "DdlAsset", path=str(bundle.ddl_path))

        fn = lambda_.Function(
            self,
            "OnEventHandler",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_asset(str(_LAMBDA_DIR)),
            timeout=Duration.minutes(15),
            memory_size=256,
        )

        asset.grant_read(fn)

        out_bucket, out_prefix = _parse_s3_uri(athena_output_s3)
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:PutObject", "s3:GetObject", "s3:AbortMultipartUpload"],
                resources=[f"arn:aws:s3:::{out_bucket}/{out_prefix}*"],
            )
        )
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:ListBucket", "s3:GetBucketLocation"],
                resources=[f"arn:aws:s3:::{out_bucket}"],
            )
        )
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "athena:StartQueryExecution",
                    "athena:GetQueryExecution",
                    "athena:StopQueryExecution",
                ],
                resources=["*"],
            )
        )
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "glue:GetDatabase",
                    "glue:CreateDatabase",
                    "glue:GetTable",
                    "glue:CreateTable",
                    "glue:UpdateTable",
                ],
                resources=["*"],
            )
        )

        provider = cr.Provider(self, "Provider", on_event_handler=fn)

        self._custom_resource = cdk.CustomResource(
            self,
            "ApplyDdl",
            service_token=provider.service_token,
            properties={
                "DatabaseName": bundle.database_name,
                "TableName": bundle.table_name,
                "Workgroup": athena_workgroup,
                "OutputLocation": athena_output_s3,
                "DdlBucket": asset.s3_bucket_name,
                "DdlKey": asset.s3_object_key,
            },
            removal_policy=RemovalPolicy.RETAIN,
        )
        self._custom_resource.node.add_dependency(asset)

        log.debug(
            "GlueDdlAthenaConstruct: db=%s table=%s workgroup=%s",
            bundle.database_name,
            bundle.table_name,
            athena_workgroup,
        )

    @property
    def custom_resource(self) -> cdk.CustomResource:
        return self._custom_resource
