"""
CDK Custom Resource handler for executing Hive DDL via AWS Athena.

Triggered on Create and Update lifecycle events. Delete is a no-op —
the Glue table is retained (RemovalPolicy.RETAIN on the CustomResource).

Environment / properties:
  DatabaseName   — target Glue database
  TableName      — target Glue table name
  Workgroup      — Athena workgroup to use
  OutputLocation — s3://bucket/prefix/ for Athena query results
  DdlBucket      — S3 bucket holding the uploaded DDL asset
  DdlKey         — S3 key of the DDL asset
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

import boto3

log = logging.getLogger()
log.setLevel(logging.INFO)

_athena = boto3.client("athena")
_s3 = boto3.client("s3")

_POLL_INTERVAL_S = 3
_MAX_WAIT_S = 840  # 14 minutes (Lambda timeout is 15 min)


def handler(event: dict, context: Any) -> dict:
    log.info("Event: %s", json.dumps(event))

    request_type = event.get("RequestType", "")
    props = event.get("ResourceProperties", {})

    if request_type == "Delete":
        log.info("Delete event — no-op (table retained in Glue catalog).")
        return _respond(event, "SUCCESS")

    ddl = _fetch_ddl(props["DdlBucket"], props["DdlKey"])
    log.info(
        "Executing DDL for %s.%s via workgroup=%s",
        props["DatabaseName"],
        props["TableName"],
        props["Workgroup"],
    )

    execution_id = _start_query(
        ddl=ddl,
        workgroup=props["Workgroup"],
        output_location=props["OutputLocation"],
        database=props["DatabaseName"],
    )
    _wait_for_completion(execution_id)

    log.info("DDL execution succeeded: execution_id=%s", execution_id)
    return _respond(event, "SUCCESS", {"ExecutionId": execution_id})


def _fetch_ddl(bucket: str, key: str) -> str:
    response = _s3.get_object(Bucket=bucket, Key=key)
    return response["Body"].read().decode("utf-8").strip()


def _start_query(
    *,
    ddl: str,
    workgroup: str,
    output_location: str,
    database: str,
) -> str:
    response = _athena.start_query_execution(
        QueryString=ddl,
        QueryExecutionContext={"Database": database},
        WorkGroup=workgroup,
        ResultConfiguration={"OutputLocation": output_location},
    )
    return response["QueryExecutionId"]


def _wait_for_completion(execution_id: str) -> None:
    elapsed = 0
    while elapsed < _MAX_WAIT_S:
        time.sleep(_POLL_INTERVAL_S)
        elapsed += _POLL_INTERVAL_S
        result = _athena.get_query_execution(QueryExecutionId=execution_id)
        state = result["QueryExecution"]["Status"]["State"]
        log.info("Query state: %s (elapsed=%ds)", state, elapsed)
        if state == "SUCCEEDED":
            return
        if state in ("FAILED", "CANCELLED"):
            reason = result["QueryExecution"]["Status"].get("StateChangeReason", "unknown")
            raise RuntimeError(
                f"Athena query {execution_id} {state}: {reason}"
            )
    raise TimeoutError(
        f"Athena query {execution_id} did not complete within {_MAX_WAIT_S}s"
    )


def _respond(event: dict, status: str, data: dict | None = None) -> dict:
    return {
        "Status": status,
        "PhysicalResourceId": event.get("PhysicalResourceId", "athena-ddl-handler"),
        "StackId": event.get("StackId", ""),
        "RequestId": event.get("RequestId", ""),
        "LogicalResourceId": event.get("LogicalResourceId", ""),
        "Data": data or {},
    }
