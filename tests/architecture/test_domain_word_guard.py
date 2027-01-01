"""The domain-word guard flags tenant words as identifier parts only."""

from pathlib import Path

from scripts.check_domain_words import AllowRule, scan, violations, words_in
from tests.conftest import REPO_ROOT


def test_words_match_as_identifier_parts() -> None:
    assert list(words_in("quota_id = QuotaLimit + AKASHA_URL + firmwareVersion + GPUs")) == [
        "quota",
        "quota",
        "akasha",
        "firmware",
        "gpu",
    ]
    assert list(words_in("quotation barracuda gpuless firm reserve")) == []


def test_guarded_dirs_are_scanned_and_tenant_dirs_are_not(tmp_path: Path) -> None:
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "leak.py").write_text("quota_code = 'x'\n")
    (tmp_path / "connectors" / "builtin").mkdir(parents=True)
    (tmp_path / "connectors" / "builtin" / "tool.py").write_text("# extend the reservation\n")
    (tmp_path / "connectors" / "gpucloud").mkdir()
    (tmp_path / "connectors" / "gpucloud" / "ok.py").write_text("quota = 1\n")

    found = {(f.path, f.word) for f in scan(tmp_path)}

    assert found == {("engine/leak.py", "quota"), ("connectors/builtin/tool.py", "reservation")}


def test_allow_rules_suppress_matching_findings(tmp_path: Path) -> None:
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "names.py").write_text("firmware = 1\n")

    rules = [AllowRule(path_glob="engine/names.py", word="firmware")]

    assert violations(tmp_path, rules) == []
    assert len(violations(tmp_path, [])) == 1


def test_repository_is_clean() -> None:
    from scripts.check_domain_words import ALLOWLIST, load_allowlist

    assert violations(REPO_ROOT, load_allowlist(ALLOWLIST)) == []
