"""The connector port's health check and description."""

from typing import ClassVar

import pytest

from engine.graph.tools import OpClass
from engine.tools.sdk import Connector, HealthCheckSpec, HealthOutcome, health_check


class Plain(Connector):
    package: ClassVar[str] = "plain"


class Twice(Connector):
    package: ClassVar[str] = "twice"

    @health_check("twice.a")
    async def a(self) -> HealthOutcome:
        return None

    @health_check("twice.b")
    async def b(self) -> HealthOutcome:
        return None


def test_defaults_describe_by_package_and_declare_no_check() -> None:
    connector = Plain()
    assert connector.connection_description().title == "plain"
    assert connector.connection_description().endpoint is None
    assert connector.bound_health_check() is None


def test_a_health_check_is_read() -> None:
    assert HealthCheckSpec("x").op_class is OpClass.READ
    with pytest.raises(ValueError, match="READ"):
        HealthCheckSpec("x", op_class=OpClass.WRITE_IDEMPOTENT)


def test_one_health_check_per_connector() -> None:
    with pytest.raises(TypeError, match="more than one"):
        Twice().bound_health_check()
