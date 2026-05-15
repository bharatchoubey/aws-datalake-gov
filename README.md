# aws-datalake-gov

GitOps-driven AWS data lake governance using AWS CDK, Lake Formation, Glue, and Athena.

## Overview

This project manages a **centralised data lake** in a dedicated AWS account. Data can live in S3 buckets across multiple AWS accounts. Users register tables by committing DDL files and control read access by committing YAML config files — no console clicks required.

## Architecture

```
Source Account(s)              Lake Account
──────────────────             ────────────────────────────────────────────
S3 Bucket (raw data)  ◄──────  Lake Formation + Glue Data Catalog
Bucket policy                  Athena (DDL execution)
(trust LF IAM role)            governance_sync Lambda (permission reconciler)
```

### CDK Stacks

| Stack | Construct ID | Purpose |
|---|---|---|
| `LakeFormationInfraStack` | `datalake-gov-{env}-infra-stack` | One-time foundation — LF settings, IAM role, Athena workgroup, S3 location registrations, governance Lambda |
| `TableRegistrationStack` | `datalake-gov-{env}-tables-stack` | DDL-driven — creates/updates Glue tables via Athena on every deploy |

## Config File Layout

```
catalog/
└── {env}/
    └── {project}/
        └── {region}/
            ├── datalake.yaml              # service-level config
            └── datalake/
                └── {database}/
                    └── {table}/
                        ├── table.ddl      # Hive DDL to register the table
                        └── table.yaml     # Lake Formation grants
```

## How to Register a Table

1. Create `catalog/dev/datalake-gov/us-east-1/datalake/{database}/{table}/table.ddl`:

```sql
CREATE EXTERNAL TABLE IF NOT EXISTS mydb.mytable (
  id STRING,
  created_at TIMESTAMP
)
STORED AS PARQUET
LOCATION 's3://source-account-bucket/mytable/'
```

2. Create `catalog/dev/datalake-gov/us-east-1/datalake/{database}/{table}/table.yaml`:

```yaml
source_account_id: "111122223333"   # account owning the S3 bucket (optional)
grants:
  - principal_arn: arn:aws:iam::123456789012:role/DataAnalystRole
    select: true
    describe: true
  - principal_arn: arn:aws:iam::999988887777:role/ExternalRole   # cross-account
    select: true
    describe: false
```

3. Open a pull request. CI runs `cdk synth` to validate. On merge:
   - `TableRegistrationStack` deploys → Glue table is created/updated
   - `governance_sync` Lambda is invoked → Lake Formation permissions reconciled

## Cross-Account S3 Access

For tables whose data lives in another AWS account, add a bucket policy in the **source account** trusting the lake account's LF service role:

```json
{
  "Effect": "Allow",
  "Principal": {
    "AWS": "arn:aws:iam::<LAKE_ACCOUNT_ID>:role/LakeFormationS3AccessRole-dev"
  },
  "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:ListBucket"],
  "Resource": [
    "arn:aws:s3:::source-account-bucket",
    "arn:aws:s3:::source-account-bucket/*"
  ]
}
```

## Service Config (`datalake.yaml`)

```yaml
athena_workgroup: datalake-gov-ddl
athena_output_s3: s3://my-lake-athena-results/datalake-gov/
catalog_s3_bucket: my-lake-catalog-bucket
lake_account_id: "123456789012"
```

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `CDK_ENV` | `dev` | Environment name (maps to catalog/ path) |
| `CDK_PROJECT` | `datalake-gov` | Project name (maps to catalog/ path) |
| `CDK_REGION` | `us-east-1` | AWS region |
| `CDK_DEFAULT_ACCOUNT` | — | AWS account ID for the lake account |
| `LOG_LEVEL` | `INFO` | Logger verbosity: DEBUG, INFO, WARNING, ERROR |

## Required GitHub Secrets

| Secret | Description |
|---|---|
| `CATALOG_S3_BUCKET` | S3 bucket name for syncing table.yaml files |
| `ATHENA_OUTPUT_S3` | s3://bucket/prefix/ for Athena query results |

## Local Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# Validate synth
CDK_ENV=dev CDK_PROJECT=datalake-gov CDK_REGION=us-east-1 \
CDK_DEFAULT_ACCOUNT=123456789012 \
npx aws-cdk@2 synth

# Run tests
pytest -q
```

## Deployment Order (first-time)

```bash
# 1. Deploy the foundation (once)
cdk deploy datalake-gov-dev-infra-stack

# 2. Register tables
cdk deploy datalake-gov-dev-tables-stack

# 3. Sync governance permissions
aws s3 sync catalog/dev/datalake-gov/us-east-1/datalake/ \
  s3://${CATALOG_S3_BUCKET}/dev/datalake-gov/us-east-1/datalake/ --delete
aws lambda invoke \
  --function-name datalake-gov-governance-sync-dev \
  /tmp/response.json && cat /tmp/response.json
```
