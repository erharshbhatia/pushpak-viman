"""Domain-word guard: run by `make check`.

Fails if a tenant or workflow word appears in the generic engine (`engine/`, including
`persistence/postgres/tables.py` and migrations) or in `connectors/builtin/`. Words are matched
as whole identifier parts, so `quota`, `Quota`, `quota_id`, and `quotaLimit` all match while
`quotation` does not. Exceptions live in `scripts/domain_words_allowlist.txt`.

Usage: python scripts/check_domain_words.py [ROOT]
"""

import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

GUARDED_DIRS = ("engine", "connectors/builtin")
SCANNED_SUFFIXES = {
    ".ini",
    ".cfg",
    ".j2",
    ".py",
    ".pyi",
    ".sql",
    ".yaml",
    ".yml",
    ".toml",
    ".json",
    ".mako",
    ".md",
    ".txt",
}
SKIPPED_PARTS = {"__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
ALLOWLIST = Path(__file__).with_name("domain_words_allowlist.txt")

# The words of the demo tenant (a GPU data centre) that no generic engine term uses. Replace them
# with the words of your own tenants.
FORBIDDEN_WORDS = frozenset(
    {
        "akasha",
        "cuda",
        "datacenter",
        "datacenters",
        "datacentre",
        "datacentres",
        "firmware",
        "gpu",
        "gpucloud",
        "gpus",
        "nvidia",
        "quota",
        "quotas",
        "reservation",
        "reservations",
        "vram",
    }
)

# Identifier parts: camelCase and snake_case split, digits dropped; plural acronyms ("GPUs")
# yield the acronym.
_PART = re.compile(r"[A-Z]{2,}(?=s(?![a-z]))|[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    word: str
    text: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: '{self.word}' in: {self.text.strip()}"


@dataclass(frozen=True, slots=True)
class AllowRule:
    path_glob: str
    word: str

    def allows(self, finding: Finding) -> bool:
        return finding.word == self.word and fnmatch(finding.path, self.path_glob)


def words_in(line: str) -> Iterator[str]:
    for part in _PART.findall(line):
        lowered = part.lower()
        if lowered in FORBIDDEN_WORDS:
            yield lowered


def scan(root: Path, *, guarded_dirs: Iterable[str] = GUARDED_DIRS) -> list[Finding]:
    findings: list[Finding] = []
    for guarded in guarded_dirs:
        base = root / guarded
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in SCANNED_SUFFIXES:
                continue
            if SKIPPED_PARTS.intersection(path.parts):
                continue
            relative = path.relative_to(root).as_posix()
            text = path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), start=1):
                findings.extend(Finding(relative, number, word, line) for word in words_in(line))
    return findings


def load_allowlist(path: Path) -> list[AllowRule]:
    """Lines: `<path glob> <word>  # reason`. The reason is mandatory."""
    rules: list[AllowRule] = []
    if not path.exists():
        return rules
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        entry, _, reason = raw.partition("#")
        if not entry.strip():
            continue
        parts = entry.split()
        if len(parts) != 2 or not reason.strip():
            raise SystemExit(f"{path}:{number}: expected '<path glob> <word>  # reason'")
        rules.append(AllowRule(path_glob=parts[0], word=parts[1].lower()))
    return rules


def violations(root: Path, rules: list[AllowRule]) -> list[Finding]:
    return [f for f in scan(root) if not any(rule.allows(f) for rule in rules)]


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path.cwd()
    found = violations(root, load_allowlist(ALLOWLIST))
    for finding in found:
        print(finding.render(), file=sys.stderr)
    if found:
        print(
            f"domain-word guard: {len(found)} tenant/workflow word(s) in generic code. Move the "
            "code to connectors/<tenant>/, graphs/, or mocks/.",
            file=sys.stderr,
        )
        return 1
    print(f"domain-word guard: clean ({', '.join(GUARDED_DIRS)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
