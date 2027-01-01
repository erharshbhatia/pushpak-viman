"""Graph validation fixtures: a validation environment wired like bootstrap, with the
test tenant's connector (`tests/reserve`)."""

from pathlib import Path

import pytest

from engine.bootstrap import build_graph_validation_env
from engine.graph.linter.context import ValidationEnv
from engine.graph.tools import TargetEnvironment
from tests.conftest import DEMO_GRAPHS
from tests.reserve.extension import install

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLES = DEMO_GRAPHS
RULES = FIXTURES / "rules"


def make_env(target: TargetEnvironment = TargetEnvironment.LOCAL) -> ValidationEnv:
    return build_graph_validation_env(target=target, extension_hooks=[install])


@pytest.fixture
def env() -> ValidationEnv:
    return make_env()
