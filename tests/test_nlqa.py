"""Tests for the approved-query natural-language Q&A component."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import duckdb
import httpx2
import pytest
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import ValidationError

import ai_assistant.nlqa.evaluator as nlqa_evaluator
from ai_assistant.nlqa.assistant import BusinessQA
from ai_assistant.nlqa.errors import (
    DailyQuotaExceededError,
    LLMRequestError,
    QuerySelectionError,
)
from ai_assistant.nlqa.evaluator import (
    _answer_is_correct,
    _model_checkpoint_name,
    _resolve_run_directory,
    calculate_expected_answers,
    load_questions,
    score_results,
)
from ai_assistant.nlqa.llm_client import (
    GeminiQuerySelector,
    LLMSelection,
    QuerySelection,
)
from ai_assistant.nlqa.query_catalog import (
    validate_read_only_sql,
    validate_selection,
)
from ai_assistant.nlqa.query_executor import execute_selection, execute_template
from ai_assistant.nlqa.schema_metadata import (
    load_metadata,
    schema_projection,
)

ROOT = Path(__file__).resolve().parents[1]


def _insert(connection, table, row):
    columns = list(row)
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(f'"{column}"' for column in columns)
    connection.execute(
        f'insert into main."{table}" ({column_sql}) values ({placeholders})',
        list(row.values()),
    )


@pytest.fixture
def qa_root(tmp_path):
    database_path = tmp_path / "data" / "warehouse" / "retailiq.duckdb"
    database_path.parent.mkdir(parents=True)
    metadata = load_metadata("baseline")
    connection = duckdb.connect(str(database_path))
    for table_name, definition in metadata["tables"].items():
        columns = ", ".join(
            f'"{column["name"]}" {column["type"]}'
            for column in definition["columns"]
        )
        connection.execute(f'create table main."{table_name}" ({columns})')

    _insert(
        connection,
        "dim_customer",
        {
            "customer_key": "C0001",
            "customer_id": "C0001",
            "customer_segment": "Standard",
            "city": "Ashford",
            "region": "North",
            "join_date": "2024-01-01",
        },
    )
    _insert(
        connection,
        "dim_customer",
        {
            "customer_key": "C0002",
            "customer_id": "C0002",
            "customer_segment": "Premium",
            "city": "Brookhaven",
            "region": "West",
            "join_date": "2024-02-01",
        },
    )
    _insert(
        connection,
        "dim_date",
        {
            "date_key": 20251105,
            "date_day": "2025-11-05",
            "day_of_month": 5,
            "day_of_week": 3,
            "day_name": "Wednesday",
            "month_number": 11,
            "month_name": "November",
            "quarter_number": 4,
            "year_number": 2025,
            "day_of_year": 309,
            "is_weekend": False,
        },
    )
    _insert(
        connection,
        "dim_date",
        {
            "date_key": 20251203,
            "date_day": "2025-12-03",
            "day_of_month": 3,
            "day_of_week": 3,
            "day_name": "Wednesday",
            "month_number": 12,
            "month_name": "December",
            "quarter_number": 4,
            "year_number": 2025,
            "day_of_year": 337,
            "is_weekend": False,
        },
    )
    for product in (
        {
            "product_key": "P0001",
            "product_id": "P0001",
            "product_name": "Synthetic Item One",
            "category": "Home",
            "unit_price": "10.00",
            "unit_cost": "6.00",
        },
        {
            "product_key": "P0002",
            "product_id": "P0002",
            "product_name": "Synthetic Item Two",
            "category": "Toys",
            "unit_price": "5.00",
            "unit_cost": "3.00",
        },
    ):
        _insert(connection, "dim_product", product)

    sales_rows = (
        {
            "sale_id": "S000001",
            "date_key": 20251105,
            "sale_date": "2025-11-05",
            "customer_key": "C0001",
            "product_key": "P0001",
            "quantity": 2,
            "unit_price": "10.00",
            "gross_revenue": "20.00",
            "sales_cost": "12.00",
            "gross_profit_before_returns": "8.00",
            "payment_method": "Card",
        },
        {
            "sale_id": "S000002",
            "date_key": 20251120,
            "sale_date": "2025-11-20",
            "customer_key": "C0002",
            "product_key": "P0002",
            "quantity": 3,
            "unit_price": "5.00",
            "gross_revenue": "15.00",
            "sales_cost": "9.00",
            "gross_profit_before_returns": "6.00",
            "payment_method": "Cash",
        },
    )
    for sale in sales_rows:
        _insert(connection, "fact_sales", sale)
    _insert(
        connection,
        "fact_returns",
        {
            "return_id": "R0001",
            "sale_id": "S000001",
            "return_date_key": 20251203,
            "return_date": "2025-12-03",
            "original_sale_date_key": 20251105,
            "original_sale_date": "2025-11-05",
            "customer_key": "C0001",
            "product_key": "P0001",
            "return_quantity": 1,
            "refund_amount": "10.00",
            "return_reason": "Synthetic reason",
        },
    )
    _insert(
        connection,
        "mart_revenue_summary",
        {
            "sale_count": 2,
            "return_count": 1,
            "gross_revenue_transaction_date": "35.00",
            "total_refunds_return_date": "10.00",
            "net_revenue_lifetime": "25.00",
            "total_sales_quantity": 5,
            "total_returned_quantity": 1,
            "return_rate_by_quantity": 0.2,
            "gross_profit_before_returns": "14.00",
        },
    )
    for month_row in (
        {
            "period_start_date": "2025-11-01",
            "reporting_basis": "transaction_date",
            "gross_revenue": "35.00",
            "total_refunds": None,
            "total_sales_quantity": 5,
            "total_returned_quantity": 1,
            "return_rate_by_quantity": 0.2,
            "gross_profit_before_returns": "14.00",
        },
        {
            "period_start_date": "2025-12-01",
            "reporting_basis": "return_date",
            "gross_revenue": None,
            "total_refunds": "10.00",
            "total_sales_quantity": None,
            "total_returned_quantity": 1,
            "return_rate_by_quantity": None,
            "gross_profit_before_returns": None,
        },
    ):
        _insert(connection, "mart_monthly_sales", month_row)
    for product_row in (
        {
            "product_key": "P0001",
            "product_id": "P0001",
            "product_name": "Synthetic Item One",
            "category": "Home",
            "unit_price": "10.00",
            "unit_cost": "6.00",
            "gross_revenue_transaction_date": "20.00",
            "total_refunds_return_date": "10.00",
            "total_sales_quantity": 2,
            "total_returned_quantity": 1,
            "return_rate_by_quantity": 0.5,
            "gross_profit_before_returns": "8.00",
        },
        {
            "product_key": "P0002",
            "product_id": "P0002",
            "product_name": "Synthetic Item Two",
            "category": "Toys",
            "unit_price": "5.00",
            "unit_cost": "3.00",
            "gross_revenue_transaction_date": "15.00",
            "total_refunds_return_date": "0.00",
            "total_sales_quantity": 3,
            "total_returned_quantity": 0,
            "return_rate_by_quantity": 0.0,
            "gross_profit_before_returns": "6.00",
        },
    ):
        _insert(connection, "mart_product_performance", product_row)
    for region_row in (
        {
            "region": "North",
            "gross_revenue_transaction_date": "20.00",
            "total_refunds_return_date": "10.00",
            "total_sales_quantity": 2,
            "total_returned_quantity": 1,
            "return_rate_by_quantity": 0.5,
            "gross_profit_before_returns": "8.00",
        },
        {
            "region": "West",
            "gross_revenue_transaction_date": "15.00",
            "total_refunds_return_date": "0.00",
            "total_sales_quantity": 3,
            "total_returned_quantity": 0,
            "return_rate_by_quantity": 0.0,
            "gross_profit_before_returns": "6.00",
        },
    ):
        _insert(connection, "mart_regional_sales", region_row)
    connection.close()
    return tmp_path


class StaticSelector:
    def __init__(self, selection):
        self.selection = selection

    def select(self, _question, _metadata):
        return LLMSelection(
            selection=self.selection,
            token_usage={
                "prompt_tokens": 17,
                "candidate_tokens": 4,
                "total_tokens": 21,
            },
            model="mock-structured-model",
        )


def test_baseline_and_enhanced_metadata_share_physical_schema():
    baseline = load_metadata("baseline", database_path=ROOT / "data/warehouse/retailiq.duckdb")
    enhanced = load_metadata("enhanced", database_path=ROOT / "data/warehouse/retailiq.duckdb")

    assert schema_projection(baseline) == schema_projection(enhanced)
    assert enhanced["metric_definitions"]["total_refunds"]
    assert enhanced["date_reporting_rules"]


def test_gemini_selector_uses_json_schema_and_validates_response_text():
    captured = {}
    structured = QuerySelection(query_id="gross_revenue_total", parameters={})
    response = SimpleNamespace(
        text=structured.model_dump_json(),
        usage_metadata=SimpleNamespace(
            prompt_token_count=100,
            candidates_token_count=10,
            total_token_count=110,
        ),
    )

    class FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            return response

    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    result = selector.select("What was gross revenue?", load_metadata("baseline"))

    assert result.selection.query_id == "gross_revenue_total"
    assert result.token_usage["total_tokens"] == 110
    assert captured["config"].response_mime_type == "application/json"
    assert captured["config"].response_json_schema["properties"]["query_id"][
        "enum"
    ]
    assert captured["config"].response_schema is None
    assert "sql_template" not in captured["contents"].lower()


def test_gemini_json_schema_regression_does_not_send_legacy_response_schema():
    captured = {}
    response = SimpleNamespace(
        text=QuerySelection(
            query_id="gross_revenue_total", parameters={}
        ).model_dump_json(),
        usage_metadata=None,
    )

    class FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            schema = kwargs["config"].response_json_schema

            def contains_additional_properties(value):
                if isinstance(value, dict):
                    return "additionalProperties" in value or any(
                        contains_additional_properties(item)
                        for item in value.values()
                    )
                if isinstance(value, list):
                    return any(
                        contains_additional_properties(item) for item in value
                    )
                return False

            if contains_additional_properties(schema):
                raise ValueError(
                    "additionalProperties is unsupported in Gemini Developer API mode"
                )
            return response

    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )
    selector.select("What was gross revenue?", load_metadata("baseline"))

    config = captured["config"]
    assert config.response_json_schema["properties"]["parameters"][
        "properties"
    ] == {
        "region": {
            "type": "string",
            "enum": ["Central", "East", "North", "South", "West"],
        },
        "month": {"type": "string"},
    }
    assert config.response_schema is None

    def contains_additional_properties(value):
        if isinstance(value, dict):
            return "additionalProperties" in value or any(
                contains_additional_properties(item) for item in value.values()
            )
        if isinstance(value, list):
            return any(contains_additional_properties(item) for item in value)
        return False

    assert not contains_additional_properties(config.response_json_schema)


def test_gemini_selector_strictly_rejects_invalid_json_response():
    response = SimpleNamespace(
        text='{"query_id":"gross_revenue_total","parameters":{},"sql":"DROP TABLE"}',
        usage_metadata=None,
    )

    class FakeModels:
        def generate_content(self, **_kwargs):
            return response

    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    with pytest.raises(LLMRequestError, match="structured validation"):
        selector.select("What was gross revenue?", load_metadata("baseline"))


@pytest.mark.parametrize(
    ("status_code", "status"),
    [(429, "RESOURCE_EXHAUSTED"), (503, "UNAVAILABLE")],
)
def test_gemini_selector_retries_transient_http_errors_twice_at_most(
    monkeypatch, status_code, status
):
    attempts = []
    delays = []
    progress_attempts = []
    request_failures = []
    response = SimpleNamespace(
        text=QuerySelection(
            query_id="gross_revenue_total", parameters={}
        ).model_dump_json(),
        usage_metadata=None,
    )

    class FakeModels:
        def generate_content(self, **_kwargs):
            attempts.append(True)
            if len(attempts) < 2:
                raise genai_errors.ServerError(
                    status_code,
                    {
                        "error": {
                            "code": status_code,
                            "status": status,
                            "message": "Temporarily unavailable",
                        }
                    },
                )
            return response

    monkeypatch.setattr("ai_assistant.nlqa.llm_client.time.sleep", delays.append)
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    result = selector.select(
        "What was gross revenue?",
        load_metadata("baseline"),
        before_request=progress_attempts.append,
        after_request_error=lambda *failure: request_failures.append(failure),
    )

    assert result.selection.query_id == "gross_revenue_total"
    assert len(attempts) == 2
    assert delays == [1.0]
    assert progress_attempts == [1, 2]
    assert len(request_failures) == 1
    assert request_failures[0][0] == 1
    assert isinstance(request_failures[0][1], genai_errors.ServerError)


def test_gemini_selector_records_exhausted_transient_requests(monkeypatch):
    attempts = []

    class FakeModels:
        def generate_content(self, **_kwargs):
            attempts.append(True)
            raise genai_errors.ServerError(
                503,
                {
                    "error": {
                        "code": 503,
                        "status": "UNAVAILABLE",
                        "message": "Temporarily unavailable",
                    }
                },
            )

    monkeypatch.setattr("ai_assistant.nlqa.llm_client.time.sleep", lambda _delay: None)
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    with pytest.raises(LLMRequestError, match=r"failed after 2 attempt"):
        selector.select("What was gross revenue?", load_metadata("baseline"))

    assert len(attempts) == 2


def test_daily_quota_details_stop_without_retry_and_keep_retry_delay(monkeypatch):
    attempts = []
    api_error = genai_errors.ClientError(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [
                            {
                                "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                                "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                                "description": "Generate content requests per day limit exceeded.",
                            }
                        ],
                    },
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": "80538s",
                    },
                ],
            }
        },
    )

    class FakeModels:
        def generate_content(self, **_kwargs):
            attempts.append(True)
            raise api_error

    monkeypatch.setattr(
        "ai_assistant.nlqa.llm_client.time.sleep",
        lambda _delay: pytest.fail("Daily quota errors must not be retried."),
    )
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="gemini-3.8-flash",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    with pytest.raises(DailyQuotaExceededError) as raised:
        selector.select("What was gross revenue?", load_metadata("baseline"))

    assert len(attempts) == 1
    assert raised.value.retry_delay == "80538s"
    assert (
        raised.value.quota_id
        == "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    )


def test_requests_per_minute_quota_remains_retryable(monkeypatch):
    attempts = []
    response = SimpleNamespace(
        text=QuerySelection(
            query_id="gross_revenue_total", parameters={}
        ).model_dump_json(),
        usage_metadata=None,
    )
    rpm_error = genai_errors.ClientError(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [
                            {
                                "quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier",
                                "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                                "description": "Generate content requests per minute limit exceeded.",
                            }
                        ],
                    },
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": "1s",
                    },
                ],
            }
        },
    )

    class FakeModels:
        def generate_content(self, **_kwargs):
            attempts.append(True)
            if len(attempts) == 1:
                raise rpm_error
            return response

    monkeypatch.setattr(
        "ai_assistant.nlqa.llm_client.time.sleep", lambda _delay: None
    )
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="gemini-3.8-flash",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    result = selector.select("What was gross revenue?", load_metadata("baseline"))

    assert result.selection.query_id == "gross_revenue_total"
    assert len(attempts) == 2


@pytest.mark.parametrize(
    "transport_error",
    [httpx2.ReadTimeout("request timed out"), httpx2.ConnectError("connection failed")],
)
def test_gemini_selector_retries_installed_http_transport_errors(
    monkeypatch, transport_error
):
    attempts = []
    response = SimpleNamespace(
        text=QuerySelection(
            query_id="gross_revenue_total", parameters={}
        ).model_dump_json(),
        usage_metadata=None,
    )

    class FakeModels:
        def generate_content(self, **_kwargs):
            attempts.append(True)
            if len(attempts) == 1:
                raise transport_error
            return response

    monkeypatch.setattr("ai_assistant.nlqa.llm_client.time.sleep", lambda _delay: None)
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    result = selector.select("What was gross revenue?", load_metadata("baseline"))

    assert result.selection.query_id == "gross_revenue_total"
    assert len(attempts) == 2


def test_gemini_selector_configures_timeout_and_disables_sdk_retries(monkeypatch):
    captured = {}
    fake_client = SimpleNamespace(models=SimpleNamespace())

    def create_client(**kwargs):
        captured.update(kwargs)
        return fake_client

    monkeypatch.setattr("ai_assistant.nlqa.llm_client.genai.Client", create_client)
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        project_root=ROOT,
    )

    options = captured["http_options"]
    assert selector.client is fake_client
    assert isinstance(options, genai_types.HttpOptions)
    assert options.timeout == 30_000
    assert options.retry_options.attempts == 1


def test_gemini_selector_does_not_retry_non_retryable_client_errors(monkeypatch):
    attempts = []

    class FakeModels:
        def generate_content(self, **_kwargs):
            attempts.append(True)
            raise genai_errors.ClientError(
                400,
                {
                    "error": {
                        "code": 400,
                        "status": "INVALID_ARGUMENT",
                        "message": "Invalid request",
                    }
                },
            )

    monkeypatch.setattr(
        "ai_assistant.nlqa.llm_client.time.sleep",
        lambda _delay: pytest.fail("Non-retryable error must not sleep."),
    )
    selector = GeminiQuerySelector(
        api_key="synthetic-test-key",
        model="mock-structured-model",
        client=SimpleNamespace(models=FakeModels()),
        project_root=ROOT,
    )

    with pytest.raises(LLMRequestError, match="failed after 1 attempt"):
        selector.select("What was gross revenue?", load_metadata("baseline"))

    assert len(attempts) == 1


def test_catalog_selection_executes_preapproved_parameterized_query(qa_root):
    selection = QuerySelection(
        query_id="gross_revenue_by_region",
        parameters={"region": "north"},
    )
    execution = execute_selection(
        selection,
        database_path=qa_root / "data/warehouse/retailiq.duckdb",
    )

    assert execution.rows == [{"region": "North", "gross_revenue": "20.00"}]
    assert execution.parameters == ("North",)
    assert "where customer.region = ?" in execution.sql_template.lower()


def test_business_qa_returns_deterministic_answer_and_usage(qa_root):
    assistant = BusinessQA(
        metadata_variant="enhanced",
        project_root=qa_root,
        selector=StaticSelector(
            QuerySelection(query_id="net_revenue_lifetime", parameters={})
        ),
    )

    result = assistant.answer("What was lifetime net revenue?")

    assert result.actual_answer == [{"net_revenue": "25.00"}]
    assert result.answer_text == "net_revenue: $25.00"
    assert result.selected_query_id == "net_revenue_lifetime"
    assert result.token_usage["total_tokens"] == 21
    assert result.error is None


def test_invalid_query_id_and_parameters_are_rejected():
    with pytest.raises(QuerySelectionError, match="Unknown approved query ID"):
        validate_selection("arbitrary_sql", {})
    with pytest.raises(QuerySelectionError, match="parameter names"):
        validate_selection("gross_revenue_by_region", {"region": "North", "sql": "DROP"})
    with pytest.raises(QuerySelectionError, match="one of"):
        validate_selection("gross_revenue_by_region", {"region": "Unknown"})
    with pytest.raises(QuerySelectionError, match="2025"):
        validate_selection("monthly_refunds", {"month": "2026-01"})


def test_mocked_llm_invalid_selection_and_parameters_are_rejected(qa_root):
    invalid_id_assistant = BusinessQA(
        project_root=qa_root,
        selector=StaticSelector(QuerySelection(query_id="raw_sql", parameters={})),
    )
    invalid_id_result = invalid_id_assistant.answer("Show arbitrary SQL.")
    assert "Unknown approved query ID" in invalid_id_result.error
    assert invalid_id_result.selected_query_id == "raw_sql"

    invalid_parameters_assistant = BusinessQA(
        project_root=qa_root,
        selector=StaticSelector(
            QuerySelection(
                query_id="gross_revenue_by_region",
                parameters={"region": "not-a-region"},
            )
        ),
    )
    invalid_parameters_result = invalid_parameters_assistant.answer(
        "Revenue in a made-up region?"
    )
    assert "one of" in invalid_parameters_result.error
    assert invalid_parameters_result.selected_query_id == "gross_revenue_by_region"


@pytest.mark.parametrize(
    "sql",
    (
        "delete from main.fact_sales",
        "select 1; drop table main.fact_sales",
        "with x as (select 1) update main.fact_sales set quantity = 0",
        "pragma database_list",
    ),
)
def test_mutation_and_administrative_sql_rejected(sql):
    with pytest.raises(QuerySelectionError):
        validate_read_only_sql(sql)


def test_structured_llm_response_cannot_include_sql():
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        QuerySelection.model_validate(
            {
                "query_id": "gross_revenue_total",
                "parameters": {},
                "sql": "drop table main.fact_sales",
            }
        )


def test_duckdb_connection_is_read_only(qa_root):
    database = qa_root / "data/warehouse/retailiq.duckdb"
    with pytest.raises(duckdb.Error):
        connection = duckdb.connect(str(database), read_only=True)
        try:
            connection.execute("delete from main.fact_sales")
        finally:
            connection.close()


def test_unsupported_question_does_not_execute_sql(qa_root):
    assistant = BusinessQA(
        project_root=qa_root,
        selector=StaticSelector(
            QuerySelection(
                query_id="unsupported",
                parameters={},
                unsupported_reason="No approved query can answer that.",
            )
        ),
    )

    result = assistant.answer("Tell me tomorrow's actual weather.")

    assert result.unsupported is True
    assert result.actual_answer is None
    assert "No approved query" in result.error
    assert result.token_usage["total_tokens"] == 21


def test_financial_reconciliation_uses_exact_decimal_answers(qa_root):
    database = qa_root / "data/warehouse/retailiq.duckdb"
    gross = execute_template("gross_revenue_total", {}, database_path=database)
    refunds = execute_template("refunds_total", {}, database_path=database)
    net = execute_template("net_revenue_lifetime", {}, database_path=database)

    assert gross.rows == [{"gross_revenue": "35.00"}]
    assert refunds.rows == [{"total_refunds": "10.00"}]
    assert net.rows == [{"net_revenue": "25.00"}]


def test_evaluation_expected_answers_are_independent_and_cover_15_questions(qa_root):
    database = qa_root / "data/warehouse/retailiq.duckdb"
    questions = load_questions()
    answers = calculate_expected_answers(database, questions)

    assert len(questions) == 15
    assert len(answers) == 15
    assert answers["revenue-gross-lifetime"] == [{"gross_revenue": "35.00"}]
    assert answers["revenue-refunds-lifetime"] == [{"total_refunds": "10.00"}]
    assert answers["revenue-net-lifetime"] == [{"net_revenue": "25.00"}]
    assert answers["return-rate-quantity"] == [
        {"return_rate_by_quantity": 0.2}
    ]
    for question in questions:
        execution = execute_template(
            question["expected_query_id"],
            question["expected_parameters"],
            database_path=database,
        )
        assert _answer_is_correct(
            answers[question["question_id"]], execution.rows
        ), question["question_id"]


def test_evaluation_scoring_counts_errors_and_unanswered_as_incorrect():
    rows = []
    for index in range(15):
        correct = index < 12
        rows.append(
            {
                "actual_answer": [{"value": index}] if correct else None,
                "query_selection_correct": correct,
                "answer_correct": correct,
                "sql_execution_success": correct,
                "latency_ms": float(index + 1),
                "token_usage": {"prompt_tokens": 10, "total_tokens": 12},
                "error": None if correct else "mock error",
                "unsupported": index == 13,
                "evaluation_status": (
                    "answered" if correct else "unsupported" if index == 13 else "failed"
                ),
                "api_failure": index == 12,
            }
        )

    metrics = score_results(rows, status="completed_with_errors")

    assert metrics["question_count"] == 15
    assert metrics["answered_count"] == 12
    assert metrics["correct_query_selection_count"] == 12
    assert metrics["numerical_answer_accuracy_pct"] == 80.0
    assert metrics["end_to_end_accuracy_pct"] == 80.0
    assert metrics["answered_question_accuracy_pct"] == 100.0
    assert metrics["evaluation_coverage_pct"] == 100.0
    assert metrics["api_failure_count"] == 1
    assert metrics["sql_execution_success_count"] == 12
    assert metrics["failed_count"] == 2
    assert metrics["unsupported_count"] == 1
    assert metrics["unanswered_count"] == 3
    assert metrics["mean_latency_ms"] == 8.0
    assert metrics["median_latency_ms"] == 8.0
    assert metrics["token_usage"]["totals"]["total_tokens"] == 180
    assert _answer_is_correct([{"amount": "1.20"}], [{"amount": "1.20"}])
    assert not _answer_is_correct([{"amount": "1.20"}], [{"amount": "1.21"}])


def test_blocked_evaluation_does_not_claim_accuracy():
    rows = [
        {
            "actual_answer": None,
            "query_selection_correct": False,
            "answer_correct": False,
            "sql_execution_success": False,
            "latency_ms": None,
            "token_usage": None,
            "error": "GEMINI_API_KEY missing",
            "unsupported": False,
            "evaluation_status": "not_evaluated",
            "api_failure": False,
        }
        for _ in range(15)
    ]

    metrics = score_results(rows, status="blocked")

    assert metrics["evaluation_status"] == "blocked"
    assert metrics["unanswered_count"] == 15
    assert metrics["answered_question_accuracy_pct"] is None
    assert metrics["evaluation_coverage_pct"] == 0.0


def test_evaluation_checkpoints_and_resumes_without_repeating_completed_questions(
    tmp_path, monkeypatch, capsys
):
    questions = load_questions()
    expected_answers = {
        question["question_id"]: [{"answer": question["question_id"]}]
        for question in questions
    }
    monkeypatch.setattr(nlqa_evaluator, "calculate_expected_answers", lambda *_: expected_answers)
    monkeypatch.setattr(
        nlqa_evaluator,
        "load_metadata",
        lambda variant, **_kwargs: {"variant": variant, "tables": {}},
    )
    monkeypatch.setattr(nlqa_evaluator, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")

    calls = []
    interruption = {"pending": True}

    class FakeSelector:
        def __init__(self, *, model, **_kwargs):
            self.model = model

    class FakeAssistant:
        def __init__(self, *, metadata_variant, selector, **_kwargs):
            self.variant = metadata_variant
            self.selector = selector

        def answer(
            self,
            question_text,
            *,
            before_request=None,
            after_request_error=None,
        ):
            question = next(
                item for item in questions if item["question"] == question_text
            )
            if before_request:
                before_request(1)
            calls.append((self.variant, question["question_id"]))
            if (
                self.variant == "baseline"
                and question["question_id"] == questions[1]["question_id"]
                and interruption["pending"]
            ):
                interruption["pending"] = False
                raise KeyboardInterrupt
            if (
                self.variant == "baseline"
                and question["question_id"] == questions[1]["question_id"]
            ):
                return SimpleNamespace(
                    as_dict=lambda: {
                        "question": question_text,
                        "metadata_variant": self.variant,
                        "selected_query_id": None,
                        "parameters": {},
                        "actual_answer": None,
                        "answer_text": None,
                        "sql_template": None,
                        "sql_parameters": (),
                        "latency_ms": 1.0,
                        "token_usage": {
                            "prompt_tokens": None,
                            "candidate_tokens": None,
                            "total_tokens": None,
                        },
                        "model": self.selector.model,
                        "unsupported": False,
                        "error": (
                            "Gemini query selection failed after 2 attempts: "
                            "ServerError: 503 UNAVAILABLE"
                        ),
                    }
                )
            return SimpleNamespace(
                as_dict=lambda: {
                    "question": question_text,
                    "metadata_variant": self.variant,
                    "selected_query_id": question["expected_query_id"],
                    "parameters": question["expected_parameters"],
                    "actual_answer": expected_answers[question["question_id"]],
                    "answer_text": question["question_id"],
                    "sql_template": "SELECT approved_template",
                    "sql_parameters": (),
                    "latency_ms": 1.0,
                    "token_usage": {"prompt_tokens": 1, "candidate_tokens": 1, "total_tokens": 2},
                    "model": self.selector.model,
                    "unsupported": False,
                    "error": None,
                }
            )

    monkeypatch.setattr(nlqa_evaluator, "GeminiQuerySelector", FakeSelector)
    monkeypatch.setattr(nlqa_evaluator, "BusinessQA", FakeAssistant)
    evidence = tmp_path / "evidence"

    partial = nlqa_evaluator.evaluate_nlqa(
        project_root=tmp_path,
        evidence_dir=evidence,
        api_key="synthetic-test-key",
    )

    assert partial["comparison_status"] == "incomplete"
    run_directory = evidence / partial["checkpoint_directory"]
    assert (run_directory / "evaluation_baseline.json").is_file()
    assert (run_directory / "evaluation_baseline.csv").is_file()
    baseline_checkpoint = json.loads(
        (run_directory / "evaluation_baseline.json").read_text(encoding="utf-8")
    )
    assert baseline_checkpoint["evaluation_status"] == "interrupted"
    assert baseline_checkpoint["results"][0]["evaluation_status"] == "answered"
    assert baseline_checkpoint["results"][1]["evaluation_status"] == "not_evaluated"
    assert "Question 1/15" in capsys.readouterr().out

    resumed = nlqa_evaluator.evaluate_nlqa(
        project_root=tmp_path,
        evidence_dir=evidence,
        api_key="synthetic-test-key",
        resume=True,
    )

    assert resumed["comparison_status"] == "completed_with_errors"
    assert calls.count(("baseline", questions[0]["question_id"])) == 1
    assert len(calls) == 1 + 1 + 14 + 15
    baseline_report = json.loads(
        (run_directory / "evaluation_baseline.json").read_text(encoding="utf-8")
    )
    enhanced_report = json.loads(
        (run_directory / "evaluation_enhanced.json").read_text(encoding="utf-8")
    )
    assert baseline_report["evaluation_status"] == "completed_with_errors"
    assert baseline_report["results"][1]["evaluation_status"] == "failed"
    assert baseline_report["results"][2]["evaluation_status"] == "answered"
    assert enhanced_report["evaluation_status"] == "completed"
    assert len(baseline_report["results"]) == len(enhanced_report["results"]) == 15


def test_model_and_configuration_use_distinct_checkpoint_directories():
    model_config = _model_checkpoint_name("gemini-3.8-flash", "a" * 64)
    other_model = _model_checkpoint_name("different-model", "a" * 64)
    other_config = _model_checkpoint_name("gemini-3.8-flash", "b" * 64)

    assert model_config == _model_checkpoint_name("gemini-3.8-flash", "a" * 64)
    assert len({model_config, other_model, other_config}) == 3


def test_fresh_same_configuration_runs_keep_separate_checkpoints(tmp_path):
    evidence = tmp_path / "evidence"
    fingerprint = "c" * 64
    first = _resolve_run_directory(
        evidence,
        model="gemini-3.8-flash",
        fingerprint=fingerprint,
        resume=False,
    )
    first.mkdir(parents=True)
    (first / "evaluation_baseline.json").write_text("{}", encoding="utf-8")
    second = _resolve_run_directory(
        evidence,
        model="gemini-3.8-flash",
        fingerprint=fingerprint,
        resume=False,
    )

    assert first != second
    second.mkdir(parents=True)
    (second / "evaluation_baseline.json").write_text("{}", encoding="utf-8")
    first_stat = first.stat()
    os.utime(
        second,
        ns=(first_stat.st_atime_ns, first_stat.st_mtime_ns + 1_000_000_000),
    )
    assert (
        _resolve_run_directory(
            evidence,
            model="gemini-3.8-flash",
            fingerprint=fingerprint,
            resume=True,
        )
        == second
    )


def test_daily_quota_stops_evaluation_and_preserves_partial_summary(
    tmp_path, monkeypatch, capsys
):
    questions = load_questions()
    expected_answers = {
        question["question_id"]: [{"answer": question["question_id"]}]
        for question in questions
    }
    monkeypatch.setattr(
        nlqa_evaluator,
        "calculate_expected_answers",
        lambda *_args: expected_answers,
    )
    monkeypatch.setattr(
        nlqa_evaluator,
        "load_metadata",
        lambda variant, **_kwargs: {"variant": variant, "tables": {}},
    )
    monkeypatch.setattr(
        nlqa_evaluator, "load_dotenv", lambda *_args, **_kwargs: None
    )
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    calls = []

    class FakeSelector:
        def __init__(self, *, model, **_kwargs):
            self.model = model

    class FakeAssistant:
        def __init__(self, *, metadata_variant, selector, **_kwargs):
            self.variant = metadata_variant
            self.selector = selector

        def answer(
            self,
            question_text,
            *,
            before_request=None,
            after_request_error=None,
        ):
            question = next(
                item for item in questions if item["question"] == question_text
            )
            calls.append((self.variant, question["question_id"]))
            if before_request:
                before_request(1)
            if (
                self.variant == "baseline"
                and question["question_id"] == questions[1]["question_id"]
            ):
                if after_request_error:
                    after_request_error(
                        1,
                        genai_errors.ClientError(
                            429,
                            {
                                "error": {
                                    "code": 429,
                                    "status": "RESOURCE_EXHAUSTED",
                                    "message": "Daily quota exhausted",
                                }
                            },
                        ),
                        2.5,
                    )
                raise DailyQuotaExceededError(
                    "Gemini daily quota exhausted. API retry delay: 80538s.",
                    retry_delay="80538s",
                    quota_id="GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                    quota_metric="generativelanguage.googleapis.com/generate_content_free_tier_requests",
                    quota_description="Generate content requests per day limit exceeded.",
                )
            return SimpleNamespace(
                as_dict=lambda: {
                    "question": question_text,
                    "metadata_variant": self.variant,
                    "selected_query_id": question["expected_query_id"],
                    "parameters": question["expected_parameters"],
                    "actual_answer": expected_answers[question["question_id"]],
                    "answer_text": question["question_id"],
                    "sql_template": "SELECT approved_template",
                    "sql_parameters": (),
                    "latency_ms": 1.0,
                    "token_usage": {"prompt_tokens": 1, "candidate_tokens": 1, "total_tokens": 2},
                    "model": self.selector.model,
                    "unsupported": False,
                    "error": None,
                    "api_failure": False,
                }
            )

    monkeypatch.setattr(nlqa_evaluator, "GeminiQuerySelector", FakeSelector)
    monkeypatch.setattr(nlqa_evaluator, "BusinessQA", FakeAssistant)
    evidence = tmp_path / "evidence"

    comparison = nlqa_evaluator.evaluate_nlqa(
        project_root=tmp_path,
        evidence_dir=evidence,
        api_key="synthetic-test-key",
    )

    run_directory = evidence / comparison["checkpoint_directory"]
    baseline = json.loads(
        (run_directory / "evaluation_baseline.json").read_text(encoding="utf-8")
    )
    enhanced = json.loads(
        (run_directory / "evaluation_enhanced.json").read_text(encoding="utf-8")
    )
    assert comparison["comparison_status"] == "quota_blocked"
    assert comparison["quota"]["retry_delay"] == "80538s"
    assert baseline["evaluation_status"] == "quota_blocked"
    assert baseline["results"][0]["evaluation_status"] == "answered"
    assert baseline["results"][1]["evaluation_status"] == "quota_blocked"
    assert baseline["results"][1]["quota_retry_delay"] == "80538s"
    assert baseline["results"][2]["evaluation_status"] == "not_evaluated"
    assert baseline["metrics"]["answered_count"] == 1
    assert baseline["metrics"]["end_to_end_accuracy_pct"] == pytest.approx(
        100 / 15, abs=0.01
    )
    assert baseline["metrics"]["answered_question_accuracy_pct"] == 100.0
    assert baseline["metrics"]["api_failure_count"] == 1
    assert baseline["metrics"]["evaluation_coverage_pct"] == pytest.approx(
        2 / 15 * 100, abs=0.01
    )
    assert enhanced["evaluation_status"] == "not_evaluated"
    assert enhanced["metrics"]["answered_count"] == 0
    assert enhanced["metrics"]["evaluation_coverage_pct"] == 0
    assert len(calls) == 2
    assert all(variant == "baseline" for variant, _ in calls)
    assert "quota-blocked" in capsys.readouterr().out
