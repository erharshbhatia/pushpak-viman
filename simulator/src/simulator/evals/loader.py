"""`load_eval_file(path)`: read and check an orchestrator eval file."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from simulator.evals.spec import EvalCase, EvalSuiteSpec


class EvalFileError(ValueError):
    """The eval file cannot be used; the message names every problem with its location."""


@dataclass(frozen=True, slots=True)
class EvalSuite:
    path: Path
    spec: EvalSuiteSpec
    graphs_root: Path

    def select(
        self,
        *,
        cases: tuple[str, ...] = (),
        families: tuple[str, ...] = (),
        tags: tuple[str, ...] = (),
    ) -> tuple[EvalCase, ...]:
        """The cases matching every filter given (all cases when none is)."""
        unknown = set(cases) - {case.id for case in self.spec.cases}
        unknown |= {f"family {f}" for f in set(families) - set(self.spec.families)}
        if unknown:
            raise EvalFileError(f"not in {self.path.name}: {', '.join(sorted(unknown))}")
        return tuple(
            case
            for case in self.spec.cases
            if (not cases or case.id in cases)
            and (not families or case.family in families)
            and (not tags or set(tags) & set(case.tags))
        )


def load_eval_file(path: Path) -> EvalSuite:
    try:
        raw = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError) as error:
        raise EvalFileError(f"{path}: {error}") from error
    try:
        spec = EvalSuiteSpec.model_validate(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise EvalFileError(f"{path}: {problems}") from error
    root = (path.parent / spec.graphs_root).resolve()
    common = spec.world.common
    if not (root / common).is_dir():
        raise EvalFileError(f"{path}: graphs_root {root} has no {common}/ directory")
    for name in sorted({name for case in spec.cases for name in case.graph_sets}):
        if not (root / name).is_dir():
            raise EvalFileError(f"{path}: graph set {name!r} is not a directory under {root}")
    return EvalSuite(path=path, spec=spec, graphs_root=root)
