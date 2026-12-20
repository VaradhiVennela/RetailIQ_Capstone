"""Fixed-dataset evaluation for baseline and enhanced schema metadata."""

import csv
import hashlib
import json
import os
import re
import statistics
import time
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import duckdb
from dotenv import load_dotenv

from ai_assistant.nlqa.assistant import BusinessQA
from ai_assistant.nlqa.errors import (
    DailyQuotaExceededError,
    LLMConfigurationError,
    NLQAError,
)
from ai_assistant.nlqa.llm_client import GeminiQuerySelector
from ai_assistant.nlqa.schema_metadata import (
    ROOT,
    MetadataVariant,
    load_metadata,
)

QUESTIONS_PATH = ROOT / "evaluation" / "nlqa_questions.json"
EVIDENCE_DIR = ROOT / "evidence" / "11_nlqa"
GENERATION_CONFIGURATION = {
    "response_mime_type": "application/json",
    "response_json_schema": (
        "QuerySelection.model_json_schema(), without unsupported "
        "additionalProperties"
    ),
    "temperature": 0,
    "http_timeout_ms": 30_000,
    "max_total_attempts": 2,
    "retry_policy": "transient failures only",
}


def load_questions(path: Path = QUESTIONS_PATH) -> list[dict[str, Any]]:
    questions = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(questions, list) or len(questions) != 15:
        raise ValueError("The fixed NLQA evaluation dataset must contain 15 questions.")
    return questions


def calculate_expected_answers(
    database_path: Path,
    questions: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Calculate gold answers from validated facts/dimensions, independent of catalog SQL."""
    questions = questions or load_questions()
    queries = {
        "revenue-gross-lifetime": """
            select sum(gross_revenue)::decimal(18,2) as gross_revenue
            from main.fact_sales
        """,
        "revenue-refunds-lifetime": """
            select sum(refund_amount)::decimal(18,2) as total_refunds
            from main.fact_returns
        """,
        "revenue-net-lifetime": """
            select
                sum(sale.gross_revenue)::decimal(18,2)
                - (select sum(refund_amount)::decimal(18,2)
                   from main.fact_returns) as net_revenue
            from main.fact_sales as sale
        """,
        "sales-transaction-count": """
            select count(sale_id)::bigint as sale_count
            from main.fact_sales
        """,
        "customer-count": """
            select count(distinct customer_key)::bigint as customer_count
            from main.fact_sales
        """,
        "customer-top-revenue": """
            select
                customer.customer_id,
                customer.customer_segment,
                sum(sale.gross_revenue)::decimal(18,2) as gross_revenue
            from main.fact_sales as sale
            join main.dim_customer as customer
                on sale.customer_key = customer.customer_key
            group by customer.customer_id, customer.customer_segment
            order by sum(sale.gross_revenue) desc, customer.customer_id
            limit 1
        """,
        "product-top-revenue": """
            select
                product.product_id,
                product.product_name,
                sum(sale.gross_revenue)::decimal(18,2)
                    as gross_revenue_transaction_date
            from main.fact_sales as sale
            join main.dim_product as product
                on sale.product_key = product.product_key
            group by product.product_id, product.product_name
            order by sum(sale.gross_revenue) desc, product.product_id
            limit 1
        """,
        "product-top-profit": """
            select
                product.product_id,
                product.product_name,
                sum(sale.gross_profit_before_returns)::decimal(18,2)
                    as gross_profit_before_returns
            from main.fact_sales as sale
            join main.dim_product as product
                on sale.product_key = product.product_key
            group by product.product_id, product.product_name
            order by sum(sale.gross_profit_before_returns) desc, product.product_id
            limit 1
        """,
        "region-top-revenue": """
            select
                customer.region,
                sum(sale.gross_revenue)::decimal(18,2)
                    as gross_revenue_transaction_date
            from main.fact_sales as sale
            join main.dim_customer as customer
                on sale.customer_key = customer.customer_key
            group by customer.region
            order by sum(sale.gross_revenue) desc, customer.region
            limit 1
        """,
        "region-north-revenue": """
            select
                customer.region,
                sum(sale.gross_revenue)::decimal(18,2) as gross_revenue
            from main.fact_sales as sale
            join main.dim_customer as customer
                on sale.customer_key = customer.customer_key
            where customer.region = ?
            group by customer.region
        """,
        "quantity-sold": """
            select sum(quantity)::bigint as total_sales_quantity
            from main.fact_sales
        """,
        "quantity-returned": """
            select sum(return_quantity)::bigint as total_returned_quantity
            from main.fact_returns
        """,
        "return-rate-quantity": """
            select
                cast(
                    (select sum(return_quantity) from main.fact_returns)
                    as decimal(18,10)
                )
                / (select sum(quantity) from main.fact_sales)
                    as return_rate_by_quantity
        """,
        "monthly-sales-november": """
            select
                sum(gross_revenue)::decimal(18,2) as gross_revenue,
                'transaction_date'::varchar as reporting_basis
            from main.fact_sales
            where sale_date >= date '2025-11-01'
              and sale_date < date '2025-12-01'
        """,
        "monthly-refunds-december": """
            select
                sum(refund_amount)::decimal(18,2) as total_refunds,
                'return_date'::varchar as reporting_basis
            from main.fact_returns
            where return_date >= date '2025-12-01'
              and return_date < date '2026-01-01'
        """,
    }

    answers: dict[str, list[dict[str, Any]]] = {}
    connection = duckdb.connect(str(database_path), read_only=True)
    try:
        for question in questions:
            question_id = question["question_id"]
            sql = queries.get(question_id)
            if sql is None:
                raise ValueError(
                    f"No independent expected-answer query for {question_id!r}."
                )
            parameters = (
                [question["expected_parameters"]["region"]]
                if question_id == "region-north-revenue"
                else []
            )
            cursor = connection.execute(sql, parameters)
            columns = [description[0] for description in cursor.description]
            answers[question_id] = [
                {
                    column: _json_value(value)
                    for column, value in zip(columns, row, strict=True)
                }
                for row in cursor.fetchall()
            ]
    finally:
        connection.close()
    return answers


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 10)
    return value


def _equal_value(expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return expected is actual
    if not isinstance(expected, bool) and not isinstance(actual, bool):
        try:
            expected_decimal = Decimal(str(expected))
            actual_decimal = Decimal(str(actual))
        except (InvalidOperation, ValueError):
            pass
        else:
            return abs(expected_decimal - actual_decimal) <= Decimal("0.00000001")
    return expected == actual


def _answer_is_correct(
    expected: list[dict[str, Any]] | None,
    actual: list[dict[str, Any]] | None,
) -> bool:
    if expected is None or actual is None or len(expected) != len(actual):
        return False
    for expected_row, actual_row in zip(expected, actual, strict=True):
        if expected_row.keys() != actual_row.keys():
            return False
        if any(
            not _equal_value(expected_row[key], actual_row[key])
            for key in expected_row
        ):
            return False
    return True


def score_results(rows: list[dict[str, Any]], *, status: str) -> dict[str, Any]:
    """Score all 15 cases; answered errors and unsupported cases are incorrect."""
    count = len(rows)
    answered = sum(row["actual_answer"] is not None for row in rows)
    selected_correct = sum(row["query_selection_correct"] is True for row in rows)
    answer_correct = sum(row["answer_correct"] is True for row in rows)
    sql_success = sum(row["sql_execution_success"] is True for row in rows)
    evaluated = sum(
        row["evaluation_status"] in ("answered", "failed", "unsupported", "quota_blocked")
        for row in rows
    )
    latencies = [
        row["latency_ms"] for row in rows if row["latency_ms"] is not None
    ]
    usage_fields = ("prompt_tokens", "candidate_tokens", "total_tokens")
    token_totals = {
        field: sum(
            row.get("token_usage", {}).get(field, 0) or 0
            for row in rows
            if row.get("token_usage")
        )
        for field in usage_fields
    }
    token_observations = {
        field: sum(
            row.get("token_usage", {}).get(field) is not None
            for row in rows
            if row.get("token_usage")
        )
        for field in usage_fields
    }
    token_totals = {
        field: total if token_observations[field] else None
        for field, total in token_totals.items()
    }
    return {
        "evaluation_status": status,
        "question_count": count,
        "evaluated_count": evaluated,
        "answered_count": answered,
        "not_evaluated_count": count - evaluated,
        "correct_query_selection_count": selected_correct,
        "query_selection_accuracy_pct": round(selected_correct / count * 100, 2),
        "numerically_correct_count": answer_correct,
        "end_to_end_accuracy_pct": round(answer_correct / count * 100, 2),
        "numerical_answer_accuracy_pct": round(answer_correct / count * 100, 2),
        "answered_question_accuracy_pct": (
            round(answer_correct / answered * 100, 2) if answered else None
        ),
        "evaluation_coverage_pct": round(evaluated / count * 100, 2),
        "sql_execution_success_count": sql_success,
        "sql_execution_success_pct": round(sql_success / count * 100, 2),
        "failed_count": sum(
            row["evaluation_status"] in ("failed", "quota_blocked")
            for row in rows
        ),
        "api_failure_count": sum(
            row.get("api_failure_count", int(row.get("api_failure") is True))
            for row in rows
        ),
        "unsupported_count": sum(row["unsupported"] is True for row in rows),
        "unanswered_count": count - answered,
        "mean_latency_ms": (
            round(statistics.mean(latencies), 3) if latencies else None
        ),
        "median_latency_ms": (
            round(statistics.median(latencies), 3) if latencies else None
        ),
        "token_usage": {
            "totals": token_totals,
            "observed_response_count": token_observations,
        },
    }


def _result_row(
    question: dict[str, Any],
    expected_answer: list[dict[str, Any]] | None,
    result: dict[str, Any] | None,
    *,
    latency_ms: float | None,
    error: str | None,
    blocked: bool,
) -> dict[str, Any]:
    actual_answer = result.get("actual_answer") if result else None
    selected_query_id = result.get("selected_query_id") if result else None
    selected_parameters = result.get("parameters", {}) if result else {}
    query_correct = (
        selected_query_id == question["expected_query_id"]
        and selected_parameters == question["expected_parameters"]
    ) if result else False
    answer_correct = _answer_is_correct(expected_answer, actual_answer)
    error = error or (result.get("error") if result else None)
    return {
        "question_id": question["question_id"],
        "question": question["question"],
        "expected_answer": expected_answer,
        "actual_answer": actual_answer,
        "actual_answer_text": result.get("answer_text") if result else None,
        "expected_query_id": question["expected_query_id"],
        "selected_query_id": selected_query_id,
        "query_selection_correct": query_correct,
        "expected_parameters": question["expected_parameters"],
        "selected_parameters": selected_parameters,
        "sql_template": result.get("sql_template") if result else None,
        "sql_parameters": result.get("sql_parameters") if result else None,
        "sql_execution_success": bool(
            result is not None and actual_answer is not None and not error
        ),
        "answer_correct": answer_correct,
        "latency_ms": latency_ms,
        "token_usage": result.get("token_usage") if result else None,
        "model": result.get("model") if result else None,
        "unsupported": bool(result and result.get("unsupported")),
        "evaluation_status": (
            "not_evaluated"
            if blocked
            else "unsupported"
            if result and result.get("unsupported")
            else "answered"
            if actual_answer is not None
            else "failed"
        ),
        "error": error,
        "api_failure": bool(result and result.get("api_failure")),
        "api_failure_count": int(bool(result and result.get("api_failure"))),
        "quota_retry_delay": None,
    }


def _write_variant_outputs(
    variant: MetadataVariant,
    *,
    status: str,
    rows: list[dict[str, Any]],
    error: str | None,
    model: str | None,
    evidence_dir: Path,
    configuration: dict[str, Any],
    configuration_fingerprint: str,
    quota_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metrics = score_results(rows, status=status)
    report = {
        "metadata_variant": variant,
        "model": model,
        "configuration": configuration,
        "configuration_fingerprint": configuration_fingerprint,
        "generation_configuration": GENERATION_CONFIGURATION,
        "query_catalog_version": "fixed-v1",
        "evaluation_dataset": "evaluation/nlqa_questions.json",
        "evaluation_status": status,
        "error": error,
        "quota": quota_info,
        "expected_answers_source": (
            "Independently calculated from validated DuckDB fact and dimension tables."
        ),
        "metrics": metrics,
        "results": rows,
    }
    json_path = evidence_dir / f"evaluation_{variant}.json"
    csv_path = evidence_dir / f"evaluation_{variant}.csv"
    json_temp = json_path.with_suffix(".json.tmp")
    json_temp.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    json_temp.replace(json_path)
    fieldnames = [
        "question_id",
        "question",
        "expected_answer",
        "actual_answer",
        "actual_answer_text",
        "expected_query_id",
        "selected_query_id",
        "query_selection_correct",
        "expected_parameters",
        "selected_parameters",
        "sql_template",
        "sql_parameters",
        "sql_execution_success",
        "answer_correct",
        "latency_ms",
        "token_usage",
        "model",
        "unsupported",
        "evaluation_status",
        "api_failure",
        "api_failure_count",
        "quota_retry_delay",
        "api_failure",
        "quota_retry_delay",
        "error",
    ]
    csv_temp = csv_path.with_suffix(".csv.tmp")
    with csv_temp.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: json.dumps(row[key], sort_keys=True)
                    if isinstance(row[key], (dict, list, tuple))
                    else row[key]
                    for key in fieldnames
                }
            )
    csv_temp.replace(csv_path)
    return report


def _configuration_fingerprint(configuration: dict[str, Any]) -> str:
    serialized = json.dumps(configuration, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _model_checkpoint_name(model: str | None, fingerprint: str) -> str:
    model_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", model or "unconfigured")
    return f"{model_slug[:64]}-{fingerprint}"


def _resolve_run_directory(
    evidence_dir: Path,
    *,
    model: str | None,
    fingerprint: str,
    resume: bool,
) -> Path:
    configuration_dir = evidence_dir / "runs" / _model_checkpoint_name(
        model, fingerprint
    )
    if resume and configuration_dir.is_dir():
        existing_runs = sorted(
            (path for path in configuration_dir.iterdir() if path.is_dir()),
            key=lambda path: path.stat().st_mtime_ns,
            reverse=True,
        )
        for run_directory in existing_runs:
            if any(
                (run_directory / f"evaluation_{variant}.json").is_file()
                for variant in ("baseline", "enhanced")
            ):
                return run_directory
    return configuration_dir / uuid.uuid4().hex


def _pending_result_row(
    question: dict[str, Any], expected_answer: list[dict[str, Any]]
) -> dict[str, Any]:
    row = _result_row(
        question,
        expected_answer,
        None,
        latency_ms=None,
        error=None,
        blocked=False,
    )
    row["evaluation_status"] = "pending"
    return row


def _load_resume_rows(
    path: Path,
    *,
    fingerprint: str,
    questions: list[dict[str, Any]],
    expected_answers: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]] | None:
    if not path.is_file():
        return None
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(
            f"Cannot resume from invalid checkpoint {path}: {error}"
        ) from error
    if not isinstance(report, dict):
        raise TypeError(
            f"Cannot resume {path.name}: checkpoint must contain a JSON object."
        )
    if report.get("configuration_fingerprint") != fingerprint:
        raise ValueError(
            f"Cannot resume {path.name}: model, metadata, dataset, or evaluation "
            "configuration differs. Start a fresh evaluation without --resume."
        )
    saved_rows = report.get("results")
    if not isinstance(saved_rows, list):
        raise TypeError(f"Cannot resume {path.name}: checkpoint results are missing.")
    valid_ids = {question["question_id"] for question in questions}
    if any(
        not isinstance(row, dict)
        or not isinstance(row.get("question_id"), str)
        for row in saved_rows
    ):
        raise TypeError(f"Cannot resume {path.name}: checkpoint rows are malformed.")
    rows_by_id = {row["question_id"]: row for row in saved_rows}
    if len(rows_by_id) != len(saved_rows):
        raise ValueError(f"Cannot resume {path.name}: duplicate question rows found.")
    if not set(rows_by_id).issubset(valid_ids):
        raise ValueError(f"Cannot resume {path.name}: checkpoint has unknown questions.")
    return [
        rows_by_id.get(question["question_id"])
        or _pending_result_row(
            question, expected_answers[question["question_id"]]
        )
        for question in questions
    ]


def evaluate_nlqa(
    *,
    project_root: Path = ROOT,
    evidence_dir: Path | None = None,
    api_key: str | None = None,
    model: str | None = None,
    resume: bool = False,
) -> dict[str, Any]:
    """Run, checkpoint, and optionally resume the fixed metadata comparison."""
    project_root = project_root.resolve()
    load_dotenv(project_root / ".env", override=False)
    evidence_dir = evidence_dir or project_root / "evidence" / "11_nlqa"
    questions = load_questions()
    database_path = project_root / "data" / "warehouse" / "retailiq.duckdb"
    expected_answers = calculate_expected_answers(database_path, questions)
    configured_model = model or os.environ.get("GEMINI_MODEL")
    variants: tuple[MetadataVariant, ...] = ("baseline", "enhanced")
    metadata_by_variant = {
        variant: load_metadata(variant, database_path=database_path)
        for variant in variants
    }
    run_configuration = {
        "model": configured_model,
        "metadata": metadata_by_variant,
        "evaluation_logic_version": "quota-aware-v1",
        "generation_configuration": GENERATION_CONFIGURATION,
        "query_catalog_version": "fixed-v1",
        "evaluation_dataset": questions,
        "expected_answers": expected_answers,
        "scoring_method": "all 15 questions; errors and unanswered count incorrect",
    }
    run_fingerprint = _configuration_fingerprint(run_configuration)
    run_directory = _resolve_run_directory(
        evidence_dir,
        model=configured_model,
        fingerprint=run_fingerprint,
        resume=resume,
    )
    run_id = run_directory.name
    run_directory.mkdir(parents=True, exist_ok=True)
    configurations: dict[str, dict[str, Any]] = {}
    fingerprints: dict[str, str] = {}
    resumed_rows: dict[str, list[dict[str, Any]] | None] = {}
    for variant in variants:
        configuration = {
            "model": configured_model,
            "metadata_variant": variant,
            "metadata": metadata_by_variant[variant],
            "run_configuration_fingerprint": run_fingerprint,
            "evaluation_logic_version": "quota-aware-v1",
            "generation_configuration": GENERATION_CONFIGURATION,
            "query_catalog_version": "fixed-v1",
            "evaluation_dataset": questions,
            "expected_answers": expected_answers,
            "scoring_method": "all 15 questions; errors and unanswered count incorrect",
        }
        configurations[variant] = configuration
        fingerprints[variant] = _configuration_fingerprint(configuration)
        resumed_rows[variant] = (
            _load_resume_rows(
                run_directory / f"evaluation_{variant}.json",
                fingerprint=fingerprints[variant],
                questions=questions,
                expected_answers=expected_answers,
            )
            if resume
            else None
        )

    reports: dict[str, dict[str, Any]] = {}
    interrupted = False
    quota_blocked = False
    quota_info: dict[str, Any] | None = None
    for variant in variants:
        rows = resumed_rows[variant] or [
            _pending_result_row(
                question, expected_answers[question["question_id"]]
            )
            for question in questions
        ]
        completed_ids = {
            row["question_id"]
            for row in rows
            if row["evaluation_status"]
            in ("answered", "failed", "unsupported")
        }
        if resume and len(completed_ids) == len(questions):
            has_errors = any(
                row["error"] and row["evaluation_status"] != "unsupported"
                for row in rows
            )
            status = "completed_with_errors" if has_errors else "completed"
            reports[variant] = _write_variant_outputs(
                variant,
                status=status,
                rows=rows,
                error=next(
                    (
                        row["error"]
                        for row in rows
                        if row["error"]
                        and row["evaluation_status"] != "unsupported"
                    ),
                    None,
                ),
                model=configured_model,
                evidence_dir=run_directory,
                configuration=configurations[variant],
                configuration_fingerprint=fingerprints[variant],
            )
            continue

        try:
            selector = GeminiQuerySelector(
                api_key=api_key,
                model=configured_model,
                project_root=project_root,
            )
            assistant = BusinessQA(
                metadata_variant=variant,
                project_root=project_root,
                selector=selector,
            )
        except LLMConfigurationError as error:
            had_completed_rows = bool(completed_ids)
            for index, question in enumerate(questions):
                if question["question_id"] not in completed_ids:
                    rows[index] = _result_row(
                        question,
                        expected_answers[question["question_id"]],
                        None,
                        latency_ms=None,
                        error=str(error),
                        blocked=True,
                    )
            status = "completed_with_errors" if had_completed_rows else "blocked"
            reports[variant] = _write_variant_outputs(
                variant,
                status=status,
                rows=rows,
                error=str(error),
                model=configured_model,
                evidence_dir=run_directory,
                configuration=configurations[variant],
                configuration_fingerprint=fingerprints[variant],
            )
            continue

        model_error = next(
            (
                row["error"]
                for row in rows
                if row["error"] and row["evaluation_status"] != "unsupported"
            ),
            None,
        )
        for index, question in enumerate(questions):
            if question["question_id"] in completed_ids:
                continue

            def print_request_progress(
                attempt: int,
                current_variant: str = variant,
                question_number: int = index + 1,
                current_question: str = question["question"],
            ) -> None:
                print(
                    f"[{current_variant}] Question {question_number}/15, "
                    f"attempt {attempt}/2: {current_question}",
                    flush=True,
                )

            def print_request_failure(
                attempt: int,
                error: Exception,
                latency_ms: float,
                current_variant: str = variant,
                question_number: int = index + 1,
            ) -> None:
                nonlocal api_failure_count
                api_failure_count += 1
                prefix = f"[{current_variant}] Question {question_number}/15"
                print(
                    f"{prefix} actual answer: None (request attempt {attempt} failed)",
                    flush=True,
                )
                print(
                    f"{prefix} FAIL | request latency: {latency_ms:.3f} ms",
                    flush=True,
                )
                print(f"{prefix} Error: {type(error).__name__}: {error}", flush=True)

            api_failure_count = 0
            started = time.perf_counter()
            try:
                result = assistant.answer(
                    question["question"],
                    before_request=print_request_progress,
                    after_request_error=print_request_failure,
                ).as_dict()
                error = result["error"]
                if error and not result["unsupported"]:
                    model_error = model_error or error
            except DailyQuotaExceededError as exception:
                latency = round((time.perf_counter() - started) * 1000, 3)
                error = str(exception)
                model_error = error
                quota_blocked = True
                quota_info = {
                    "quota_id": exception.quota_id,
                    "quota_metric": exception.quota_metric,
                    "quota_description": exception.quota_description,
                    "retry_delay": exception.retry_delay,
                }
                row = _result_row(
                    question,
                    expected_answers[question["question_id"]],
                    None,
                    latency_ms=latency,
                    error=error,
                    blocked=False,
                )
                row["evaluation_status"] = "quota_blocked"
                row["api_failure"] = True
                row["api_failure_count"] = api_failure_count
                row["quota_retry_delay"] = exception.retry_delay
                rows[index] = row
                for remaining in rows[index + 1 :]:
                    if remaining["evaluation_status"] == "pending":
                        remaining["evaluation_status"] = "not_evaluated"
                print(
                    f"[{variant}] Question {index + 1}/15 actual answer: None",
                    flush=True,
                )
                print(
                    f"[{variant}] FAIL | latency: {latency:.3f} ms",
                    flush=True,
                )
                print(
                    f"[{variant}] Daily quota exhausted; API retry delay: "
                    f"{exception.retry_delay or 'not provided'}",
                    flush=True,
                )
                print(f"[{variant}] Error: {error}", flush=True)
                reports[variant] = _write_variant_outputs(
                    variant,
                    status="quota_blocked",
                    rows=rows,
                    error=error,
                    model=configured_model,
                    evidence_dir=run_directory,
                    configuration=configurations[variant],
                    configuration_fingerprint=fingerprints[variant],
                    quota_info=quota_info,
                )
                break
            except KeyboardInterrupt:
                interrupted = True
                model_error = "Evaluation interrupted by user."
                for remaining in rows[index:]:
                    if remaining["evaluation_status"] == "pending":
                        remaining["evaluation_status"] = "not_evaluated"
                reports[variant] = _write_variant_outputs(
                    variant,
                    status="interrupted",
                    rows=rows,
                    error=model_error,
                    model=configured_model,
                    evidence_dir=run_directory,
                    configuration=configurations[variant],
                    configuration_fingerprint=fingerprints[variant],
                )
                break
            except (NLQAError, OSError, TypeError, ValueError) as exception:
                result = None
                error = f"{type(exception).__name__}: {exception}"
                model_error = model_error or error
            latency = round((time.perf_counter() - started) * 1000, 3)
            row = _result_row(
                question,
                expected_answers[question["question_id"]],
                result,
                latency_ms=latency,
                error=error,
                blocked=False,
            )
            row["api_failure_count"] = max(
                row["api_failure_count"], api_failure_count
            )
            rows[index] = row
            if error and not (result and result.get("unsupported")):
                model_error = model_error or error
            print(
                f"[{variant}] Question {index + 1}/15 actual answer: "
                f"{row['actual_answer_text'] if row['actual_answer_text'] is not None else 'None'}",
                flush=True,
            )
            print(
                f"[{variant}] {'PASS' if row['answer_correct'] else 'FAIL'} "
                f"| latency: {latency:.3f} ms",
                flush=True,
            )
            if error:
                print(f"[{variant}] Error: {error}", flush=True)

            interim_status = "in_progress"
            reports[variant] = _write_variant_outputs(
                variant,
                status=interim_status,
                rows=rows,
                error=model_error,
                model=configured_model,
                evidence_dir=run_directory,
                configuration=configurations[variant],
                configuration_fingerprint=fingerprints[variant],
            )

        if interrupted:
            break
        if quota_blocked:
            break
        status = "completed" if not model_error else "completed_with_errors"
        reports[variant] = _write_variant_outputs(
            variant,
            status=status,
            rows=rows,
            error=model_error,
            model=configured_model,
            evidence_dir=run_directory,
            configuration=configurations[variant],
            configuration_fingerprint=fingerprints[variant],
        )

    for variant in variants:
        if variant in reports:
            continue
        rows = resumed_rows[variant] or [
            _pending_result_row(
                question, expected_answers[question["question_id"]]
            )
            for question in questions
        ]
        completed_count = sum(
            row["evaluation_status"]
            in ("answered", "failed", "unsupported")
            for row in rows
        )
        saved_path = run_directory / f"evaluation_{variant}.json"
        saved_status = "not_started"
        saved_error = None
        if quota_blocked:
            for row in rows:
                if row["evaluation_status"] == "pending":
                    row["evaluation_status"] = "not_evaluated"
            if completed_count == len(questions):
                saved_status = (
                    "completed_with_errors"
                    if any(row["error"] for row in rows)
                    else "completed"
                )
            elif completed_count:
                saved_status = "quota_blocked"
            else:
                saved_status = "not_evaluated"
            saved_error = "Evaluation stopped after daily quota exhaustion."
        elif resume and saved_path.is_file():
            saved_report = json.loads(saved_path.read_text(encoding="utf-8"))
            saved_error = saved_report.get("error")
            if completed_count == len(questions):
                saved_status = saved_report.get("evaluation_status", "completed")
        reports[variant] = _write_variant_outputs(
            variant,
            status=saved_status,
            rows=rows,
            error=saved_error,
            model=configured_model,
            evidence_dir=run_directory,
            configuration=configurations[variant],
            configuration_fingerprint=fingerprints[variant],
            quota_info=quota_info if quota_blocked else None,
        )

    baseline = reports["baseline"]
    enhanced = reports["enhanced"]
    completed_statuses = ("completed", "completed_with_errors")
    comparison_ready = all(
        reports[name]["evaluation_status"] in completed_statuses
        for name in variants
    )
    all_completed = all(
        reports[name]["evaluation_status"] == "completed" for name in variants
    )
    all_blocked = all(
        reports[name]["evaluation_status"] == "blocked" for name in variants
    )
    before_accuracy = baseline["metrics"]["numerical_answer_accuracy_pct"]
    after_accuracy = enhanced["metrics"]["numerical_answer_accuracy_pct"]
    comparison_status = (
        "quota_blocked"
        if quota_blocked
        else "completed"
        if all_completed
        else "completed_with_errors"
        if comparison_ready
        else "blocked"
        if all_blocked
        else "incomplete"
    )
    accuracy_difference = (
        round(after_accuracy - before_accuracy, 2)
        if before_accuracy is not None and after_accuracy is not None
        else None
    )
    comparison = {
        "comparison_status": comparison_status,
        "run_id": run_id,
        "configuration_fingerprint": run_fingerprint,
        "checkpoint_directory": run_directory.resolve()
        .relative_to(evidence_dir.resolve())
        .as_posix(),
        "model": configured_model,
        "generation_configuration": GENERATION_CONFIGURATION,
        "query_catalog_version": "fixed-v1",
        "evaluation_dataset": "evaluation/nlqa_questions.json",
        "metadata_only_experiment_change": True,
        "baseline": baseline["metrics"],
        "enhanced": enhanced["metrics"],
        "before_accuracy_pct": before_accuracy,
        "after_accuracy_pct": after_accuracy,
        "baseline_answered_question_accuracy_pct": baseline["metrics"][
            "answered_question_accuracy_pct"
        ],
        "enhanced_answered_question_accuracy_pct": enhanced["metrics"][
            "answered_question_accuracy_pct"
        ],
        "baseline_evaluation_coverage_pct": baseline["metrics"][
            "evaluation_coverage_pct"
        ],
        "enhanced_evaluation_coverage_pct": enhanced["metrics"][
            "evaluation_coverage_pct"
        ],
        "accuracy_improvement_percentage_points": accuracy_difference,
        "accuracy_difference_is_provisional": not comparison_ready
        and not all_blocked,
        "error": (
            "Daily quota exhausted; evaluation stopped."
            if quota_blocked
            else "All cases were attempted, but one or more failed."
            if comparison_ready and not all_completed
            else "Evaluation was interrupted or not all cases completed."
            if not comparison_ready and not all_blocked
            else "One or both metadata runs were blocked before model evaluation."
            if all_blocked
            else None
        ),
        "quota": quota_info,
    }
    comparison_json_temp = run_directory / "comparison.json.tmp"
    comparison_json_temp.write_text(
        json.dumps(comparison, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    comparison_json_temp.replace(run_directory / "comparison.json")
    comparison_csv_temp = run_directory / "comparison.csv.tmp"
    with comparison_csv_temp.open("w", newline="", encoding="utf-8") as csv_file:
        fields = (
            "metadata_variant",
            "evaluation_status",
            "accuracy_pct",
            "answered_question_accuracy_pct",
            "evaluation_coverage_pct",
            "query_selection_accuracy_pct",
            "sql_execution_success_pct",
            "api_failure_count",
            "evaluated_count",
            "not_evaluated_count",
            "failed_count",
            "unsupported_count",
            "unanswered_count",
            "mean_latency_ms",
            "median_latency_ms",
            "total_tokens",
        )
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()
        for variant in ("baseline", "enhanced"):
            metrics = reports[variant]["metrics"]
            writer.writerow(
                {
                    "metadata_variant": variant,
                    "evaluation_status": reports[variant]["evaluation_status"],
                    "accuracy_pct": metrics["numerical_answer_accuracy_pct"],
                    "answered_question_accuracy_pct": metrics[
                        "answered_question_accuracy_pct"
                    ],
                    "evaluation_coverage_pct": metrics["evaluation_coverage_pct"],
                    "query_selection_accuracy_pct": metrics[
                        "query_selection_accuracy_pct"
                    ],
                    "sql_execution_success_pct": metrics[
                        "sql_execution_success_pct"
                    ],
                    "failed_count": metrics["failed_count"],
                    "api_failure_count": metrics["api_failure_count"],
                    "evaluated_count": metrics["evaluated_count"],
                    "not_evaluated_count": metrics["not_evaluated_count"],
                    "unsupported_count": metrics["unsupported_count"],
                    "unanswered_count": metrics["unanswered_count"],
                    "mean_latency_ms": metrics["mean_latency_ms"],
                    "median_latency_ms": metrics["median_latency_ms"],
                    "total_tokens": (
                        metrics["token_usage"]["totals"]["total_tokens"]
                        if metrics["token_usage"]
                        else None
                    ),
                }
            )
        writer.writerow(
            {
                "metadata_variant": "improvement_percentage_points",
                "evaluation_status": comparison["comparison_status"],
                "accuracy_pct": comparison[
                    "accuracy_improvement_percentage_points"
                ],
            }
        )
    comparison_csv_temp.replace(run_directory / "comparison.csv")

    for variant in variants:
        metrics = reports[variant]["metrics"]
        print(
            f"Final {variant} end-to-end accuracy: "
            f"{metrics['end_to_end_accuracy_pct']}% "
            f"({metrics['numerically_correct_count']}/15); "
            f"answered-question accuracy: "
            f"{metrics['answered_question_accuracy_pct']}%; "
            f"coverage: {metrics['evaluation_coverage_pct']}% "
            f"({metrics['evaluated_count']}/15); "
            f"API failures: {metrics['api_failure_count']}; "
            f"mean latency: {metrics['mean_latency_ms']} ms; "
            f"median latency: {metrics['median_latency_ms']} ms "
            f"[{reports[variant]['evaluation_status']}]",
            flush=True,
        )
    difference_label = (
        "provisional; evaluation incomplete"
        if comparison["accuracy_difference_is_provisional"]
        else comparison_status
    )
    print(
        "Accuracy difference (enhanced - baseline): "
        f"{accuracy_difference} percentage points [{difference_label}]",
        flush=True,
    )
    if interrupted:
        print("Evaluation interrupted; completed cases were checkpointed.", flush=True)
    if quota_blocked:
        print(
            "Evaluation quota-blocked; API retry delay: "
            f"{quota_info['retry_delay'] if quota_info else 'not provided'}",
            flush=True,
        )
    return comparison
