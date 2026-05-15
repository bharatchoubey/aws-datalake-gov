from __future__ import annotations

import os
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import aws_cdk as cdk

from config.loader import YamlConfigLoader, discover_table_bundles
from config.models.datalake import DatalakeConfig
from logger import get_logger
from stacks.infra_stack import LakeFormationInfraStack
from stacks.table_registration_stack import TableRegistrationStack

log = get_logger(__name__)

ENV = os.environ.get("CDK_ENV", "dev")
PROJECT = os.environ.get("CDK_PROJECT", "datalake-gov")
REGION = os.environ.get("CDK_REGION", "us-east-1")

_CATALOG_ROOT = Path(__file__).resolve().parent.parent / "catalog"


def main() -> None:
    log.info(
        "aws-datalake-gov synth  CDK_ENV=%s  CDK_PROJECT=%s  CDK_REGION=%s",
        ENV, PROJECT, REGION,
    )
    try:
        app = cdk.App()
        loader = YamlConfigLoader(catalog_root=_CATALOG_ROOT)
        config: DatalakeConfig = loader.load("datalake", ENV, PROJECT, REGION)  # type: ignore[assignment]

        bundles = discover_table_bundles(
            catalog_root=_CATALOG_ROOT,
            environment=ENV,
            project=PROJECT,
            stack_region=REGION,
            lake_account_id=config.lake_account_id,
        )

        LakeFormationInfraStack(app, config, bundles)
        TableRegistrationStack(app, config, bundles)

        log.info(
            "Synthesis complete: %d table bundle(s)  "
            "ddl=%d  grants=%d",
            len(bundles),
            sum(1 for b in bundles if b.has_ddl()),
            sum(1 for b in bundles if b.has_grants()),
        )
        app.synth()

    except (FileNotFoundError, ValueError, KeyError) as exc:
        log.error("Synthesis failed: %s", exc)
        sys.exit(1)
    except Exception as exc:
        log.exception("Unexpected error during synthesis: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
