"""V001: structure matches the schema.

Most structural errors are found while parsing (unknown fields, wrong types, unknown node
types); this rule adds the checks a schema can't express, such as node id format.
"""

import re

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.common import IDENTIFIER

CODE = "V001"
_ID = re.compile(IDENTIFIER)


@lint_rule(CODE, "Structure matches the schema")
def check(context: LintContext) -> list[Diagnostic]:
    return [
        context.diagnostics.at(
            CODE, ("nodes", node_id), f"node id '{node_id}' must be lowercase with underscores"
        )
        for node_id in context.graph.nodes
        if not _ID.match(node_id)
    ]
