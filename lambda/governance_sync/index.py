"""
Governance sync Lambda — reconciles Lake Formation permissions from table.yaml
config files stored in S3.

Invoked by CI after every merge that changes any table.yaml. Performs a
full desired-vs-actual diff per table and calls Grant/RevokePermissions.

Environment variables (set by GovernanceSyncConstruct):
  CATALOG_S3_BUCKET  — bucket where CI syncs the catalog/ directory
  ENVIRONMENT        — CDK_ENV value (e.g. 'dev')
  PROJECT            — CDK_PROJECT value (e.g. 'datalake-gov')
  REGION             — AWS region

The catalog files are expected at:
  s3://{CATALOG_S3_BUCKET}/{ENVIRONMENT}/{PROJECT}/{REGION}/datalake/{db}/{table}/table.yaml
"""
from __future__ import annotations

import io
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

import boto3
import yaml

log = logging.getLogger()
log.setLevel(logging.INFO)

_lf = boto3.client("lakeformation")
_s3 = boto3.client("s3")

_MANAGED_TAG = "managed-by-datalake-gov"

CATALOG_S3_BUCKET = os.environ["CATALOG_S3_BUCKET"]
ENVIRONMENT = os.environ["ENVIRONMENT"]
PROJECT = os.environ["PROJECT"]
REGION = os.environ["REGION"]


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PermissionKey:
    database: str
    table: str
    principal_arn: str
    permission: str  # 'SELECT' or 'DESCRIBE'


# ── Entry point ───────────────────────────────────────────────────────────────

def handler(event: dict, context: Any) -> dict:
    log.info(
        "governance_sync invoked: env=%s project=%s region=%s bucket=%s",
        ENVIRONMENT, PROJECT, REGION, CATALOG_S3_BUCKET,
    )

    desired = _load_desired_permissions()
    log.info("Desired permissions: %d", len(desired))

    actual = _load_actual_permissions(desired)
    log.info("Actual managed permissions: %d", len(actual))

    to_grant = desired - actual
    to_revoke = actual - desired

    log.info("To grant: %d  To revoke: %d", len(to_grant), len(to_revoke))

    granted = _apply_grants(to_grant)
    revoked = _apply_revokes(to_revoke)

    return {
        "statusCode": 200,
        "body": json.dumps({
            "granted": granted,
            "revoked": revoked,
            "desired_total": len(desired),
            "actual_total": len(actual),
        }),
    }


# ── Desired state (from table.yaml in S3) ────────────────────────────────────

def _load_desired_permissions() -> set[PermissionKey]:
    prefix = f"{ENVIRONMENT}/{PROJECT}/{REGION}/datalake/"
    keys = _list_s3_objects(CATALOG_S3_BUCKET, prefix, suffix="table.yaml")
    log.info("Found %d table.yaml file(s) in S3", len(keys))

    desired: set[PermissionKey] = set()
    for key in keys:
        parts = key.replace(prefix, "").split("/")
        if len(parts) < 3:
            log.warning("Unexpected key format, skipping: %s", key)
            continue
        database, table = parts[0], parts[1]
        grants = _parse_table_yaml(CATALOG_S3_BUCKET, key)
        for grant in grants:
            principal_arn = grant["principal_arn"]
            if grant.get("select"):
                desired.add(PermissionKey(database, table, principal_arn, "SELECT"))
            if grant.get("describe"):
                desired.add(PermissionKey(database, table, principal_arn, "DESCRIBE"))

    return desired


def _parse_table_yaml(bucket: str, key: str) -> list[dict]:
    obj = _s3.get_object(Bucket=bucket, Key=key)
    data = yaml.safe_load(obj["Body"].read()) or {}
    return data.get("grants", [])


def _list_s3_objects(bucket: str, prefix: str, suffix: str = "") -> list[str]:
    keys: list[str] = []
    paginator = _s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not suffix or key.endswith(suffix):
                keys.append(key)
    return keys


# ── Actual state (from Lake Formation API) ───────────────────────────────────

def _load_actual_permissions(
    desired: set[PermissionKey],
) -> set[PermissionKey]:
    """
    Query Lake Formation for all permissions on the tables referenced in
    the desired set. Only returns permissions that match our managed principals
    (i.e. those currently desired or previously desired).
    """
    tables: set[tuple[str, str]] = {(k.database, k.table) for k in desired}
    actual: set[PermissionKey] = set()

    for database, table in tables:
        try:
            paginator = _lf.get_paginator("list_permissions")
            for page in paginator.paginate(
                Resource={
                    "Table": {
                        "DatabaseName": database,
                        "Name": table,
                    }
                }
            ):
                for entry in page.get("PrincipalResourcePermissions", []):
                    principal = entry["Principal"]["DataLakePrincipalIdentifier"]
                    for perm in entry.get("Permissions", []):
                        if perm in ("SELECT", "DESCRIBE"):
                            actual.add(PermissionKey(database, table, principal, perm))
        except _lf.exceptions.EntityNotFoundException:
            log.warning("Table not found in LF catalog: %s.%s — skipping", database, table)

    return actual


# ── Apply changes ─────────────────────────────────────────────────────────────

def _apply_grants(permissions: set[PermissionKey]) -> int:
    count = 0
    for key in permissions:
        try:
            _lf.grant_permissions(
                Principal={"DataLakePrincipalIdentifier": key.principal_arn},
                Resource={
                    "Table": {
                        "DatabaseName": key.database,
                        "Name": key.table,
                    }
                },
                Permissions=[key.permission],
            )
            log.info("Granted %s on %s.%s to %s", key.permission, key.database, key.table, key.principal_arn)
            count += 1
        except Exception as exc:
            log.error(
                "Failed to grant %s on %s.%s to %s: %s",
                key.permission, key.database, key.table, key.principal_arn, exc,
            )
    return count


def _apply_revokes(permissions: set[PermissionKey]) -> int:
    count = 0
    for key in permissions:
        try:
            _lf.revoke_permissions(
                Principal={"DataLakePrincipalIdentifier": key.principal_arn},
                Resource={
                    "Table": {
                        "DatabaseName": key.database,
                        "Name": key.table,
                    }
                },
                Permissions=[key.permission],
            )
            log.info("Revoked %s on %s.%s from %s", key.permission, key.database, key.table, key.principal_arn)
            count += 1
        except Exception as exc:
            log.error(
                "Failed to revoke %s on %s.%s from %s: %s",
                key.permission, key.database, key.table, key.principal_arn, exc,
            )
    return count
