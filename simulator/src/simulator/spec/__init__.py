"""Pydantic models for a graph's `tests.yaml` (graph-format §12)."""

from simulator.spec.checks import AssertSpec, BindingExpect, ExpectSpec
from simulator.spec.common import ctx_path, is_reference, reference_path
from simulator.spec.scenario import Scenario, TestSuite
from simulator.spec.script import (
    ENTRY_KINDS,
    ActionEntry,
    AdvanceEntry,
    Attachment,
    ButtonPress,
    ContactEntry,
    ContactSpec,
    CrashEntry,
    EventEntry,
    EventSpec,
    ExpectEntry,
    FaultEntry,
    FaultSpec,
    ModelAnswer,
    ScriptEntry,
    TypedText,
    UserEntry,
    UserInput,
)

__all__ = [
    "ENTRY_KINDS",
    "ActionEntry",
    "AdvanceEntry",
    "AssertSpec",
    "Attachment",
    "BindingExpect",
    "ButtonPress",
    "ContactEntry",
    "ContactSpec",
    "CrashEntry",
    "EventEntry",
    "EventSpec",
    "ExpectEntry",
    "ExpectSpec",
    "FaultEntry",
    "FaultSpec",
    "ModelAnswer",
    "Scenario",
    "ScriptEntry",
    "TestSuite",
    "TypedText",
    "UserEntry",
    "UserInput",
    "ctx_path",
    "is_reference",
    "reference_path",
]
