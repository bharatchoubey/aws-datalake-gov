from __future__ import annotations

import os

import aws_cdk as cdk
from constructs import Construct

from config.models.base import BaseConfig
from logger import get_logger

log = get_logger(__name__)


class BaseServiceStack(cdk.Stack):
    """
    Abstract base for every service-specific CDK Stack.

    CDK's Stack uses an incompatible metaclass with abc.ABC, so the abstract
    contract is enforced via NotImplementedError in _build(). Subclasses that
    omit _build() will fail at synth time.

    Stack ID convention: {project}-{environment}-{service}-stack
    e.g. datalake-gov-dev-infra-stack

    Usage::

        class LakeFormationInfraStack(BaseServiceStack):
            def _build(self) -> None:
                # create CDK constructs here
    """

    def __init__(
        self,
        scope: Construct,
        service_name: str,
        config: BaseConfig,
        **kwargs,
    ) -> None:
        construct_id = f"{config.project}-{config.environment}-{service_name}-stack"
        account = os.environ.get("CDK_DEFAULT_ACCOUNT")
        env = cdk.Environment(account=account, region=config.region)
        super().__init__(scope, construct_id, env=env, **kwargs)

        self._config = config
        self._service_name = service_name

        cdk.Tags.of(self).add("project", config.project)
        cdk.Tags.of(self).add("environment", config.environment)
        cdk.Tags.of(self).add("managed-by", "aws-datalake-gov")
        cdk.Tags.of(self).add("service", service_name)

        log.info(
            "Initializing stack: id=%s project=%s service=%s region=%s",
            construct_id,
            config.project,
            service_name,
            config.region,
        )

        try:
            self._build()
        except Exception as exc:
            log.error("Failed to build stack '%s': %s", construct_id, exc)
            raise

    def _build(self) -> None:
        """
        Template method — subclasses must override to create CDK resources.
        Called automatically at the end of __init__.
        """
        raise NotImplementedError(f"{self.__class__.__name__} must implement _build()")
