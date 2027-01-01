"""Graph extension hook: `connectors_gpucloud.extension:install`.

Registers the `gpucloud.*` types, the signature of every operation (from the same
declarations the gateway runs), two expression functions, and the vocabulary of values one
workflow may carry into another.
"""

import re
from collections.abc import Callable

from connectors_gpucloud.connector import GpuCloudConnector
from connectors_gpucloud.models import InstanceOperationEvent
from engine.expr.unknown import Unknown, Value
from engine.graph.extensions import GraphExtensions
from engine.graph.model_types import type_defs_from_model
from engine.graph.vocabulary import VocabularyEntry
from engine.tools.catalog import register_connector

EVENT_TYPES = (InstanceOperationEvent,)
"""Payloads of the events graphs wait for, exported besides the operations' types."""

# `named_account` is what a customer says, so it never identifies them: it only selects among
# the accounts their verified contact opens. No entry holds the confirmed customer, because
# every workflow looks the account up again from that contact.
VOCABULARY = (
    VocabularyEntry(
        name="named_account",
        type="string",
        description="the Akasha Compute account the customer names: its ID, such as AK-1001, "
        "or its registered email address",
        pii=True,
    ),
    VocabularyEntry(
        name="instance_id",
        type="string",
        description="the ID of the GPU instance the customer means, such as gpu-nil-01",
    ),
)

_ACCOUNT_ID = re.compile(r"AK-\d{4}", re.IGNORECASE)
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_PHONE = re.compile(r"\+?[\d\s-]{7,20}")


def _matches(*patterns: re.Pattern[str]) -> Callable[[Value | Unknown], Value | Unknown]:
    def check(value: Value | Unknown) -> Value | Unknown:
        if isinstance(value, Unknown):
            return value
        if not isinstance(value, str):
            return False
        return any(pattern.fullmatch(value.strip()) for pattern in patterns)

    return check


def install(ext: GraphExtensions) -> None:
    register_connector(ext, GpuCloudConnector)
    for model in EVENT_TYPES:
        for type_def in type_defs_from_model(GpuCloudConnector.package, model):
            ext.types.register(type_def)
    ext.functions.function("gpucloud.is_account_id", arity=1)(_matches(_ACCOUNT_ID))
    ext.functions.function("gpucloud.is_customer_identifier", arity=1)(
        _matches(_ACCOUNT_ID, _EMAIL, _PHONE)
    )
    for entry in VOCABULARY:
        ext.vocabulary.register(entry)
