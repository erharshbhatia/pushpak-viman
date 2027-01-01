"""Graph extension hook of the test tenant: `tests.reserve.extension:install`."""

import re
from typing import Final

from engine.expr.unknown import Unknown, Value
from engine.graph.extensions import GraphExtensions
from engine.graph.model_types import type_defs_from_model
from engine.tools.catalog import register_connector
from tests.reserve.connector import ReserveConnector
from tests.reserve.models import ACCOUNT_ID_PATTERN, ApprovalPageEvent, RenewalEvent

HOOK: Final = "tests.reserve.extension:install"
_ACCOUNT_ID: Final = re.compile(ACCOUNT_ID_PATTERN)


def _is_account_id(value: Value | Unknown) -> Value | Unknown:
    if isinstance(value, Unknown):
        return value
    return isinstance(value, str) and bool(_ACCOUNT_ID.match(value))


def install(extensions: GraphExtensions) -> None:
    register_connector(extensions, ReserveConnector)
    for model in (RenewalEvent, ApprovalPageEvent):
        for type_def in type_defs_from_model(ReserveConnector.package, model):
            extensions.types.register(type_def)
    extensions.functions.function("reserve.is_account_id", arity=1)(_is_account_id)
