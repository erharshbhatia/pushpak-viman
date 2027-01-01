import pytest

from engine.application.builder.diagnosis import (
    Blame,
    DiagnosisCategory,
    DiagnosisCheck,
    DiagnosisEvidence,
    DiagnosisStep,
    FixAction,
    diagnose,
    route_difference,
    summarize,
)


@pytest.mark.parametrize(
    ("category", "blame", "action"),
    [
        ("EXPECTATION_MISMATCH", "WORKFLOW", "EDIT_WORKFLOW"),
        ("ROUTE_DIVERGED", "TEST_DATA", "EDIT_TEST_DATA"),
        ("ROUTE_STOPPED", "WORKFLOW", "EDIT_WORKFLOW"),
        ("ACTION_REFUSED", "TEST", "EDIT_TEST"),
        ("UNHANDLED_TOOL_ERROR", "WORKFLOW", "EDIT_WORKFLOW"),
        ("WAIT_NEVER_ENDS", "WORKFLOW", "EDIT_WORKFLOW"),
        ("LOOP_LIMIT", "WORKFLOW", "EDIT_WORKFLOW"),
        ("DUPLICATE_WRITE", "WORKFLOW", "EDIT_WORKFLOW"),
        ("NO_OUTCOME", "WORKFLOW", "EDIT_WORKFLOW"),
        ("UNEXPECTED_END", "WORKFLOW", "EDIT_WORKFLOW"),
        ("HARNESS_ERROR", "ENGINE", "RERUN"),
        ("DATA_UNSATISFIABLE", "TEST_DATA", "CREATE_TEST_DATA"),
        ("DATA_CHANGES_MID_RUN", "TEST_DATA", "CREATE_TEST_DATA"),
        ("NO_DRIVER", "TEST", "EDIT_TEST"),
        ("CONTRADICTORY_CONDITIONS", "WORKFLOW", "EDIT_WORKFLOW"),
        ("NEEDS_MODEL", "ENVIRONMENT", "CONFIGURE"),
        ("STALE_TEST", "TEST", "RERUN"),
        ("INVALID_TEST_DATA", "TEST_DATA", "EDIT_TEST_DATA"),
    ],
)
def test_diagnosis_category_has_author_guidance(category: str, blame: str, action: str) -> None:
    result = diagnose(
        DiagnosisCategory(category),
        step=DiagnosisStep(index=2, node="gate", expected_edge="gate->finish:yes"),
        fixture="fixture-1",
    )
    assert result.blame is Blame(blame)
    assert 0 < len(result.headline) <= 120
    assert result.why
    fix = result.fixes[0]
    assert fix.action is FixAction(action)
    assert 0 < len(fix.title) <= 70
    assert "gate->finish:yes" not in fix.detail
    assert fix.target.edge == "gate->finish:yes"
    assert fix.target.entry_index == 2
    assert fix.target.fixture == "fixture-1"
    if category == "NEEDS_MODEL":
        assert fix.target.setting == "GOOGLE_API_KEY"


def test_mid_run_fix_keeps_the_field_in_its_target_not_as_a_fragment() -> None:
    diagnosis = diagnose(
        DiagnosisCategory.DATA_CHANGES_MID_RUN,
        step=DiagnosisStep(node="check_quote"),
        target_detail="ctx.payable.net",
        why="The quote needs a different amount",
    )
    fix = diagnosis.fixes[0]
    assert fix.detail == "Split the run at 'Check quote' and give each test a separate fixture."
    assert fix.target.check == "ctx.payable.net"
    assert diagnosis.why == "The quote needs a different amount."


def test_mismatch_fix_does_not_propose_formatted_reply_evidence() -> None:
    mismatch = diagnose(
        DiagnosisCategory.EXPECTATION_MISMATCH,
        evidence=DiagnosisEvidence(
            checks=(DiagnosisCheck(check="says", expected="'hello'", actual="replies [Hi there]"),)
        ),
    )
    assert mismatch.fixes[1].target.suggested_value is None
    assert "suggested_value" not in mismatch.fixes[1].target.model_dump(mode="json")


def test_mismatch_renders_the_check_name_but_not_the_bare_values() -> None:
    result = diagnose(
        DiagnosisCategory.EXPECTATION_MISMATCH,
        evidence=DiagnosisEvidence(
            checks=(
                DiagnosisCheck(check="ctx.flag", expected="ctx.new_flag", actual="crm.old_flag"),
            )
        ),
        expectation_value="crm.old_flag",
        has_expectation_value=True,
    )
    assert result.headline == "Test: flag was crm.old_flag; expected ctx.new_flag."
    assert "ctx.new_flag for flag" in result.fixes[0].detail
    assert "crm.old_flag for flag" in result.fixes[1].detail
    assert result.fixes[1].target.suggested_value == "crm.old_flag"


def test_mismatch_fix_proposes_actual_value_and_counts_instances() -> None:
    mismatch = diagnose(
        DiagnosisCategory.EXPECTATION_MISMATCH,
        evidence=DiagnosisEvidence(
            checks=(DiagnosisCheck(check="outcome", expected="DONE", actual="STOPPED"),)
        ),
        expectation_value="STOPPED",
        has_expectation_value=True,
    )
    fix = mismatch.fixes[1]
    assert fix.action is FixAction.UPDATE_EXPECTATION
    assert fix.target.check == "outcome"
    assert fix.target.suggested_value == "STOPPED"
    model = diagnose(DiagnosisCategory.NEEDS_MODEL)
    assert summarize([mismatch, model, model]).model_dump(mode="json") == {
        "by_blame": {"WORKFLOW": 1, "ENVIRONMENT": 2},
        "by_category": {"EXPECTATION_MISMATCH": 1, "NEEDS_MODEL": 2},
        "total": 3,
    }


@pytest.mark.parametrize(
    ("taken", "index"), [(("a", "b"), None), (("a", "c"), 1), (("a",), 1), (("a", "b", "c"), 2)]
)
def test_route_difference_locates_first_changed_or_missing_edge(
    taken: tuple[str, ...], index: int | None
) -> None:
    assert route_difference(("a", "b"), taken).diverged_at == index
