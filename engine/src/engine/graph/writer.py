"""Plain data → readable YAML 1.2 (`ruamel.yaml`), the inverse of `graph/loader.py`.

Block style throughout; multi-line strings (templates, descriptions) as literal blocks so they
read as written. What `load_graph_file` reads back from the output equals the input data.
Comments cannot be carried: stored graphs never held them, so only an
optional header comment is written.
"""

import io
from collections.abc import Mapping, Sequence

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import LiteralScalarString

WIDTH = 100


def dump_yaml(data: Mapping[str, object], *, header: str | None = None) -> str:
    """`data` (dicts, lists, scalars) as YAML text, with `header` as leading `#` lines."""
    document = _convert(data)
    assert isinstance(document, CommentedMap)
    if header:
        document.yaml_set_start_comment(header)
    yaml = YAML(typ="rt")
    yaml.default_flow_style = False
    yaml.width = WIDTH
    yaml.indent(mapping=2, sequence=4, offset=2)
    buffer = io.StringIO()
    yaml.dump(document, buffer)
    return buffer.getvalue()


def _convert(value: object) -> object:
    if isinstance(value, Mapping):
        mapping = CommentedMap()
        for key, item in value.items():
            mapping[str(key)] = _convert(item)
        return mapping
    if isinstance(value, Sequence) and not isinstance(value, str):
        return CommentedSeq(_convert(item) for item in value)
    if isinstance(value, str) and "\n" in value and _literal_safe(value):
        return LiteralScalarString(value)
    return value


def _literal_safe(text: str) -> bool:
    """A literal block keeps the text exactly only without trailing spaces on its lines and
    with at most one final newline; anything else is written as a quoted string."""
    lines = text.split("\n")
    return all(line == line.rstrip() for line in lines) and not text.endswith("\n\n")
