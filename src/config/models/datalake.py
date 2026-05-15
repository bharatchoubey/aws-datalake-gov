from __future__ import annotations

from dataclasses import dataclass, field

from config.models.base import BaseConfig


@dataclass
class DatalakeConfig(BaseConfig):
    """
    Top-level configuration for the datalake governance service.

    Loaded from ``catalog/{env}/{project}/{region}/datalake.yaml``.

    Fields:
        athena_workgroup:    Name of the Athena workgroup used for DDL execution.
        athena_output_s3:    S3 URI (s3://bucket/prefix/) for Athena query results.
        catalog_s3_bucket:   S3 bucket where table.yaml files are synced for the
                             governance_sync Lambda to read at runtime.
        lake_account_id:     AWS account ID of the lake account (used for LF
                             resource registration and principal ARN validation).
    """

    athena_workgroup: str
    athena_output_s3: str
    catalog_s3_bucket: str
    lake_account_id: str

    def validate(self) -> None:
        super().validate()
        if not self.athena_workgroup:
            raise ValueError("'athena_workgroup' must be a non-empty string.")
        if not self.athena_output_s3.startswith("s3://"):
            raise ValueError("'athena_output_s3' must start with s3://")
        if not self.athena_output_s3.endswith("/"):
            raise ValueError("'athena_output_s3' must end with /")
        if not self.catalog_s3_bucket:
            raise ValueError("'catalog_s3_bucket' must be a non-empty string.")
        if not self.lake_account_id.isdigit() or len(self.lake_account_id) != 12:
            raise ValueError("'lake_account_id' must be a 12-digit AWS account ID.")

    @classmethod
    def from_dict(cls, project: str, environment: str, region: str, data: dict) -> "DatalakeConfig":
        return cls(
            project=project,
            environment=environment,
            region=region,
            athena_workgroup=data["athena_workgroup"],
            athena_output_s3=data["athena_output_s3"],
            catalog_s3_bucket=data["catalog_s3_bucket"],
            lake_account_id=str(data["lake_account_id"]),
        )
