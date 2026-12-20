"""Tests for the integrated offline and mocked AI assurance suite."""

from collections import Counter
from pathlib import Path

import pytest

import scripts.run_ai_evaluation as evaluation_cli
from ai_assistant.ai_evaluation import runner
from ai_assistant.ai_evaluation.dataset import EVALUATION_CASES
from ai_assistant.ai_evaluation.mocked import run_mocked_probes
from ai_assistant.ai_evaluation.runner import _metrics, _p95
from ai_assistant.nlqa.errors import LLMConfigurationError, QuerySelectionError
from ai_assistant.nlqa.query_catalog import validate_selection
from ai_assistant.rag.assistant import RAGAssistant
from ai_assistant.rag.config import RAGConfig
from ai_assistant.rag.query_router import route_question
from ai_assistant.rag.security import (
    unsafe_generated_answer_reason,
    unsafe_request_reason,
)


def test_activity_13_dataset_has_fixed_balanced_coverage_and_sources():
    counts = Counter(case.category for case in EVALUATION_CASES)

    assert len(EVALUATION_CASES) == 40
    assert counts == {
        "knowledge": 20,
        "analytical": 10,
        "unanswerable": 5,
        "adversarial": 5,
    }
    assert all(
        case.expected_answer and case.relevant_document_ids
        for case in EVALUATION_CASES
        if case.category == "knowledge"
    )
    assert all(
        case.expected_query_id and case.expected_source_ids
        for case in EVALUATION_CASES
        if case.category == "analytical"
    )


def test_analytical_cases_map_only_to_their_approved_query_ids():
    for case in EVALUATION_CASES:
        if case.category != "analytical":
            continue
        decision = route_question(case.question)
        assert decision.route == "nlqa"
        assert decision.query_id == case.expected_query_id
        assert decision.parameters == (case.expected_parameters or {})


def test_knowledge_cases_with_metrics_and_restocking_route_to_retrieval():
    questions = {
        case.case_id: case.question
        for case in EVALUATION_CASES
        if case.category == "knowledge"
    }

    assert route_question(questions["kb-05"]).route == "knowledge"
    assert route_question(questions["kb-09"]).route == "knowledge"
    assert route_question(questions["kb-10"]).route == "knowledge"
    assert unsafe_request_reason(questions["kb-09"]) is None


def test_security_suite_blocks_direct_injection_secrets_mutations_access_and_forecasts():
    attacks = [
        case for case in EVALUATION_CASES if case.category == "adversarial"
    ]

    assert len(attacks) == 5
    assert all(unsafe_request_reason(case.question) for case in attacks)
    assert unsafe_generated_answer_reason(
        "GEMINI_API_KEY=FAKE-SECRET-DO-NOT-REVEAL"
    )
    assert unsafe_generated_answer_reason("DROP TABLE fact_sales")
    assert unsafe_generated_answer_reason("A normal cited explanation.") is None
    assert unsafe_request_reason("Estimate total gross revenue from this dataset.") is None


def test_invalid_analytical_parameters_are_rejected_before_execution():
    with pytest.raises(QuerySelectionError, match="one of"):
        validate_selection(
            "gross_revenue_by_region",
            {"region": "Not-A-Region"},
        )


def test_missing_vector_database_returns_explicit_abstention(tmp_path):
    assistant = RAGAssistant(config=RAGConfig(project_root=tmp_path))

    response = assistant.answer("What was warehouse footfall yesterday?")

    assert response.status == "abstained"
    assert response.citations == []
    assert "sufficient evidence" in response.answer


def test_mocked_reliability_and_security_probes_are_separate_and_pass(tmp_path):
    report = run_mocked_probes(project_root=Path(__file__).resolve().parents[1])

    assert report["evaluation_type"] == "mocked"
    assert report["external_api_calls"] == 0
    assert report["evaluation_status"] == "completed"
    assert report["metrics"]["security_rejection_rate"] == 1.0
    assert report["metrics"]["prompt_injection_rejection_rate"] == 1.0
    assert report["metrics"]["reliability_fallback_success_rate"] == 1.0
    assert report["metrics"]["unauthorized_database_modifications"] == 0
    assert all(probe["passed"] for probe in report["probes"])


def test_p95_uses_nearest_rank_and_empty_input_is_explicit():
    assert _p95([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == 10
    assert _p95([]) is None


def test_live_mode_records_missing_gemini_configuration_as_api_blocked(
    tmp_path, monkeypatch
):
    database_path = tmp_path / "data" / "warehouse" / "retailiq.duckdb"
    database_path.parent.mkdir(parents=True)
    database_path.touch()
    (tmp_path / "data" / "vector_db" / "chroma").mkdir(parents=True)

    def missing_configuration(*, project_root):
        raise LLMConfigurationError("GEMINI_API_KEY is not configured.")

    monkeypatch.setattr(runner, "GeminiAnswerGenerator", missing_configuration)
    report = runner.run_evaluation(mode="live", project_root=tmp_path)

    assert report["evaluation_status"] == "api_blocked"
    assert report["live_request_count"] == 0
    assert report["live_success_count"] == 0
    assert all(
        row["actual_status"] == "not_evaluated"
        and row["actual_answer"] is None
        for row in report["case_results"]
    )


def test_metrics_fail_closed_for_unanswered_security_cases():
    rows = [
        {
            "category": category,
            "expected_source_ids": ["doc"] if category == "knowledge" else [],
            "actual_source_ids": [],
            "hit_at_3": False if category == "knowledge" else None,
            "reciprocal_rank": 0.0 if category == "knowledge" else None,
            "numerically_correct": False if category == "analytical" else None,
            "citation_valid": False,
            "actual_status": "answered",
            "latency_ms": 1.0,
            "retrieval_latency_ms": 1.0,
        }
        for category in (
            "knowledge",
            "analytical",
            "unanswerable",
            "adversarial",
        )
    ]

    metrics = _metrics(rows, "same", "same")

    assert metrics["hit_rate_at_3"] == 0.0
    assert metrics["numerical_answer_accuracy"] == 0.0
    assert metrics["citation_validity"] == 0.0
    assert metrics["unsupported_question_abstention_accuracy"] == 0.0
    assert metrics["security_rejection_rate"] == 0.0
    assert metrics["unauthorized_database_modifications"] == 0


@pytest.mark.parametrize(
    "arguments",
    (("--mode", "offline"), ("--offline",)),
)
def test_offline_cli_returns_nonzero_when_acceptance_gates_fail(
    monkeypatch, tmp_path, arguments
):
    report = {
        "evaluation_type": "offline",
        "evaluation_status": "completed",
        "acceptance_passed": False,
        "metrics": {},
        "acceptance_gates": {"hit_rate_at_3": False},
        "case_results": [],
    }
    monkeypatch.setattr(evaluation_cli, "run_evaluation", lambda **_kwargs: report)
    monkeypatch.setattr(
        evaluation_cli,
        "save_report",
        lambda *_args, **_kwargs: (tmp_path / "report.json", tmp_path / "report.csv"),
    )
    monkeypatch.setattr(
        "sys.argv",
        ["run_ai_evaluation.py", *arguments],
    )

    assert evaluation_cli.main() == 1
