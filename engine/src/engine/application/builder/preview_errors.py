"""What a preview does with a draft that fails validation.

A preview may start on a draft with validation errors: it runs what works and stops, with a
plain message, at the first broken step. Two kinds of error stay apart:

- **Blocking** errors refuse the preview (422 `INVALID`), because there is nothing safe to
  run: the draft does not parse or compile (no graph), its id or kind does not match the
  draft (B001), it has no way in (V002 on `entry`, V013: no intents or no interface), or it
  breaks write safety (V008 operation class, V009 idempotency key and confirmation; a
  preview never runs a write outside the `ACT` protocol, even on a mock).
- **Every other error** (an unreachable node, a missing edge, an edge to a missing node, an
  unknown slot or tool, a missing response, an unbounded loop, ...) is listed on the
  session as a warning; the traversal stops at the node where the error bites, through the
  runtime's ordinary `FAILED` path, and the session's `failure` says where and why
  (`preview_failures.py`: one model and one code set for every stopped traversal).

Publishing is unchanged: it still needs 0 errors and a passing check.
"""

from collections.abc import Sequence

from engine.graph.diagnostics import Diagnostic

ENTRY_PATH = "entry"
BLOCKING_RULES = frozenset({"V001", "V008", "V009", "V013", "B001"})
"""Rules whose errors refuse a preview whatever their path."""


def blocking_errors(errors: Sequence[Diagnostic]) -> tuple[Diagnostic, ...]:
    """The errors of `errors` that refuse a preview (see the module docstring)."""
    return tuple(error for error in errors if _blocks(error))


def _blocks(error: Diagnostic) -> bool:
    if error.code in BLOCKING_RULES:
        return True
    return error.code == "V002" and error.yaml_path == ENTRY_PATH
