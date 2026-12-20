"""Safe aggregations over real structured RetailIQ request log records."""

import math
import statistics
from collections import Counter
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) and parsed >= 0 else None


def _percentile_95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[index], 3)


def aggregate_requests(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    status_counts = Counter(
        str(row.get("request_status", "unknown")) for row in records
    )
    route_counts = Counter(
        str(row.get("request_route", "unknown")) for row in records
    )
    traffic_counts = Counter(
        str(row.get("traffic_type", "unknown")) for row in records
    )
    latencies = [
        value
        for row in records
        if (value := _number(row.get("total_latency_ms"))) is not None
    ]
    token_fields = ("prompt_tokens", "candidate_tokens", "total_tokens")
    token_sums: dict[str, int | None] = {}
    for field in token_fields:
        values = [
            row[field]
            for row in records
            if isinstance(row.get(field), int)
            and not isinstance(row.get(field), bool)
            and row[field] >= 0
        ]
        token_sums[field] = sum(values) if values else None
    errors = Counter(
        str(row["error_category"])
        for row in records
        if row.get("error_category")
        and row.get("request_status") not in ("abstained", "blocked")
    )
    retry_values = [
        row["retry_count"]
        for row in records
        if isinstance(row.get("retry_count"), int)
        and not isinstance(row.get("retry_count"), bool)
        and row["retry_count"] >= 0
    ]
    live_rows = [row for row in records if row.get("traffic_type") == "live"]
    priced_costs = [
        value
        for row in live_rows
        if (value := _number(row.get("estimated_api_cost_usd"))) is not None
    ]
    cost_unavailable = any(
        row.get("cost_status") not in ("estimated", "not_applicable")
        for row in live_rows
    )
    estimated_cost = (
        None
        if not live_rows or cost_unavailable or len(priced_costs) != len(live_rows)
        else round(sum(priced_costs), 8)
    )
    return {
        "total_requests": total,
        "successful_requests": status_counts.get("answered", 0),
        "failed_requests": status_counts.get("failed", 0),
        "abstained_requests": status_counts.get("abstained", 0),
        "security_rejections": sum(
            row.get("security_rejected") is True
            or row.get("request_status") == "blocked"
            for row in records
        ),
        "success_rate": (
            round(status_counts.get("answered", 0) / total, 6) if total else None
        ),
        "sql_requests": route_counts.get("sql", 0),
        "rag_requests": route_counts.get("rag", 0),
        "offline_requests": traffic_counts.get("offline", 0),
        "live_llm_requests": sum(
            int(row.get("live_request_count") or 0) for row in live_rows
        ),
        "mocked_requests": traffic_counts.get("mocked", 0),
        "development_test_requests": traffic_counts.get("development_test", 0),
        "mean_latency_ms": (
            round(statistics.fmean(latencies), 3) if latencies else None
        ),
        "median_latency_ms": (
            round(statistics.median(latencies), 3) if latencies else None
        ),
        "p95_latency_ms": _percentile_95(latencies),
        "token_consumption": token_sums,
        "estimated_api_cost_usd": estimated_cost,
        "cost_status": (
            "unavailable"
            if live_rows and estimated_cost is None
            else "estimated"
            if estimated_cost is not None
            else "no_priced_live_requests"
        ),
        "error_distribution": dict(sorted(errors.items())),
        "requests_with_retries": sum(value > 0 for value in retry_values),
        "total_retries": sum(retry_values),
        "request_status_distribution": dict(sorted(status_counts.items())),
        "request_route_distribution": dict(sorted(route_counts.items())),
        "traffic_type_distribution": dict(sorted(traffic_counts.items())),
    }
