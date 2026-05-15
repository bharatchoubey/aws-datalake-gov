from __future__ import annotations

from pathlib import Path

import yaml

from config.base import BaseConfigLoader
from config.models.base import BaseConfig
from config.models.datalake import DatalakeConfig
from config.models.table import (
    GrantEntry,
    TableGovernanceBundle,
    load_grants_from_yaml,
    load_source_account_from_yaml,
)
from logger import get_logger

log = get_logger(__name__)

_SERVICE_FACTORIES = {
    "datalake": DatalakeConfig.from_dict,
}

_CATALOG_ROOT = Path(__file__).parents[2] / "catalog"


class YamlConfigLoader(BaseConfigLoader):
    """
    Loads service configuration from YAML files at:

        catalog/{env}/{project}/{region}/{service}.yaml

    The path root is resolved relative to the project root so the loader
    works regardless of the working directory CDK is invoked from.
    """

    def __init__(self, catalog_root: Path | None = None) -> None:
        self._catalog_root = catalog_root or _CATALOG_ROOT

    def load(self, service: str, env: str, project: str, region: str) -> BaseConfig:
        path = self._resolve_path(service, env, project, region)
        log.info(
            "Loading config: service=%s env=%s project=%s region=%s path=%s",
            service, env, project, region, path,
        )
        try:
            raw = self._read_file(str(path))
            self._validate(raw)
            factory = self._get_factory(service)
            config = factory(project, env, region, raw)
            log.debug(
                "Config loaded successfully: service=%s project=%s env=%s region=%s",
                service, project, env, region,
            )
            return config
        except FileNotFoundError:
            log.error(
                "Config file not found: %s  "
                "(expected: catalog/{env}/{project}/{region}/{service}.yaml)",
                path,
            )
            raise
        except (ValueError, KeyError) as exc:
            log.error(
                "Invalid config for service=%s project=%s env=%s: %s",
                service, project, env, exc,
            )
            raise

    def _read_file(self, path: str) -> dict:
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(
                f"Config file not found: {file_path}\n"
                "Expected: catalog/{env}/{project}/{region}/{service}.yaml"
            )
        try:
            with file_path.open("r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        except yaml.YAMLError as exc:
            raise ValueError(f"Failed to parse YAML file '{file_path}': {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Config file must be a YAML mapping. Got: {type(data).__name__}")
        return data

    def _validate(self, data: dict) -> None:
        if not data:
            raise ValueError("Config file is empty.")

    def _resolve_path(self, service: str, env: str, project: str, region: str) -> Path:
        return self._catalog_root / env / project / region / f"{service}.yaml"

    @staticmethod
    def _get_factory(service: str):
        if service not in _SERVICE_FACTORIES:
            supported = ", ".join(sorted(_SERVICE_FACTORIES))
            raise KeyError(
                f"No config factory for service '{service}'. Supported: [{supported}]"
            )
        return _SERVICE_FACTORIES[service]


def discover_table_bundles(
    *,
    catalog_root: Path,
    environment: str,
    project: str,
    stack_region: str,
    lake_account_id: str | None,
) -> list[TableGovernanceBundle]:
    """
    Walk catalog/{env}/{project}/{region}/datalake/{database}/{table}/.

    Each directory that contains a table.ddl and/or table.yaml becomes
    one TableGovernanceBundle. Directories with neither are skipped.
    """
    base = catalog_root / environment / project / stack_region / "datalake"
    if not base.is_dir():
        log.warning("Datalake catalog root does not exist: %s", base)
        return []

    bundles: list[TableGovernanceBundle] = []
    for db_dir in sorted(base.iterdir()):
        if not db_dir.is_dir():
            continue
        database_name = db_dir.name
        for table_dir in sorted(db_dir.iterdir()):
            if not table_dir.is_dir():
                continue
            table_name = table_dir.name
            ddl_path = table_dir / "table.ddl"
            yaml_path = table_dir / "table.yaml"

            ddl_text: str | None = None
            if ddl_path.is_file():
                ddl_text = ddl_path.read_text(encoding="utf-8").strip()
                if not ddl_text:
                    raise ValueError(f"Empty table.ddl: {ddl_path}")

            grants: list[GrantEntry] = []
            source_account_id: str | None = None
            if yaml_path.is_file():
                grants = load_grants_from_yaml(yaml_path)
                source_account_id = load_source_account_from_yaml(yaml_path)

            if ddl_text is None and not grants:
                continue

            bundle = TableGovernanceBundle(
                region=stack_region,
                database_name=database_name,
                table_name=table_name,
                source_dir=table_dir,
                ddl_path=ddl_path if ddl_text else None,
                ddl_text=ddl_text,
                grants=grants,
                source_account_id=source_account_id,
            )
            bundle.validate(stack_region, lake_account_id)
            bundles.append(bundle)
            log.info(
                "Discovered bundle: %s.%s  ddl=%s grants=%d source_account=%s",
                database_name,
                table_name,
                bundle.has_ddl(),
                len(grants),
                source_account_id or "(same account)",
            )

    return bundles
