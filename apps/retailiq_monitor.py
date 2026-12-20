"""Local operational dashboard and interactive RetailIQ assistant demo."""

import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag import RAGAssistant, RAGConfig
from monitoring.assistant import ObservedRAGAssistant
from monitoring.metrics import aggregate_requests
from monitoring.observability import OperationalLogger


def _log_path() -> Path:
    configured = os.environ.get("RETAILIQ_MONITOR_LOG")
    if configured is None:
        configured = dotenv_values(ROOT / ".env").get("RETAILIQ_MONITOR_LOG")
    return Path(configured).expanduser() if configured else (
        ROOT / "data" / "monitoring" / "assistant_requests.jsonl"
    )


def _read_records(path: Path) -> tuple[list[dict[str, Any]], int]:
    if not path.is_file():
        return [], 0
    records: list[dict[str, Any]] = []
    invalid_lines = 0
    with path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                invalid_lines += 1
                continue
            if isinstance(record, dict):
                records.append(record)
            else:
                invalid_lines += 1
    return records, invalid_lines


def _filtered_records(
    records: list[dict[str, Any]],
    date_range: tuple[date, date] | None,
    traffic_type: str,
    request_route: str = "All",
) -> list[dict[str, Any]]:
    selected = []
    for row in records:
        timestamp = pd.to_datetime(row.get("timestamp_utc"), utc=True, errors="coerce")
        if pd.isna(timestamp):
            continue
        if date_range and not (
            date_range[0] <= timestamp.date() <= date_range[1]
        ):
            continue
        if traffic_type != "All" and row.get("traffic_type") != traffic_type:
            continue
        if request_route != "All" and row.get("request_route") != request_route:
            continue
        selected.append(row)
    return selected


def _render_dashboard() -> None:
    path = _log_path()
    records, invalid_lines = _read_records(path)
    st.caption(f"Reading actual structured request events from `{path}`.")
    if invalid_lines:
        st.warning(f"Skipped {invalid_lines} malformed JSONL record(s).")
    if not records:
        st.info("No request records are available yet. Use the Assistant tab or run the demo traffic script.")
        return

    timestamps = [
        pd.to_datetime(row.get("timestamp_utc"), utc=True, errors="coerce")
        for row in records
    ]
    valid_timestamps = [value.date() for value in timestamps if not pd.isna(value)]
    default_range = (
        (min(valid_timestamps), max(valid_timestamps))
        if valid_timestamps
        else (date.today(), date.today())
    )
    date_filter = st.date_input(
        "UTC date range",
        value=default_range,
        key="monitor_date_range",
    )
    if isinstance(date_filter, tuple) and len(date_filter) == 2:
        selected_range = (date_filter[0], date_filter[1])
    else:
        selected_range = None
    known_types = sorted(
        {str(row.get("traffic_type", "unknown")) for row in records}
    )
    traffic_filter, route_filter = st.columns(2)
    traffic_type = traffic_filter.selectbox(
        "Traffic category", ["All", *known_types]
    )
    known_routes = sorted(
        {str(row.get("request_route", "unknown")) for row in records}
    )
    request_route = route_filter.selectbox("Request route", ["All", *known_routes])
    filtered = _filtered_records(
        records,
        selected_range,
        traffic_type,
        request_route,
    )
    metrics = aggregate_requests(filtered)

    labels = (
        ("Requests", "total_requests"),
        ("Successful", "successful_requests"),
        ("Failed", "failed_requests"),
        ("Abstained", "abstained_requests"),
        ("Security rejections", "security_rejections"),
    )
    cards = st.columns(len(labels))
    for column, (label, key) in zip(cards, labels, strict=True):
        column.metric(label, metrics[key])
    st.metric(
        "Success rate",
        "Unavailable" if metrics["success_rate"] is None
        else f"{metrics['success_rate']:.1%}",
    )
    st.caption(
        "Traffic categories: offline, live LLM, mocked evaluation, and development tests. "
        "Only records actually present in the selected log are counted."
    )

    frame = pd.DataFrame(filtered)
    if not frame.empty:
        for column in (
            "trace_id",
            "traffic_type",
            "request_route",
            "request_status",
            "total_latency_ms",
            "model_name",
            "prompt_tokens",
            "candidate_tokens",
            "total_tokens",
            "estimated_api_cost_usd",
            "error_category",
        ):
            if column not in frame:
                frame[column] = pd.NA
        frame["timestamp_utc"] = pd.to_datetime(
            frame["timestamp_utc"], utc=True, errors="coerce"
        )
        frame["request_day"] = frame["timestamp_utc"].dt.date
        left, right = st.columns(2)
        volume = (
            frame.groupby(["request_day", "traffic_type"], dropna=False)
            .size()
            .reset_index(name="requests")
        )
        if not volume.empty:
            left.plotly_chart(
                px.line(volume, x="request_day", y="requests", color="traffic_type",
                        title="Request volume over time"),
                use_container_width=True,
            )
        routes = frame.groupby("request_route").size().reset_index(name="requests")
        right.plotly_chart(
            px.pie(routes, names="request_route", values="requests",
                   title="SQL versus RAG request distribution"),
            use_container_width=True,
        )

        left, right = st.columns(2)
        latency = frame[pd.to_numeric(frame["total_latency_ms"], errors="coerce").notna()]
        if not latency.empty:
            left.plotly_chart(
                px.histogram(latency, x="total_latency_ms", color="request_status",
                             title="Observed request latency (ms)"),
                use_container_width=True,
            )
        statuses = frame.groupby("request_status").size().reset_index(name="requests")
        right.plotly_chart(
            px.bar(statuses, x="request_status", y="requests",
                   title="Success, failure, abstention, and blocked requests"),
            use_container_width=True,
        )

        token_rows = frame[frame["model_name"].notna()].copy()
        token_fields = ["prompt_tokens", "candidate_tokens", "total_tokens"]
        if not token_rows.empty:
            token_rows[token_fields] = token_rows[token_fields].apply(
                pd.to_numeric, errors="coerce"
            )
            token_model = token_rows.groupby("model_name")[token_fields].sum(
                min_count=1
            ).reset_index()
            st.plotly_chart(
                px.bar(
                    token_model.melt(
                        id_vars="model_name",
                        var_name="token_type",
                        value_name="tokens",
                    ),
                    x="model_name",
                    y="tokens",
                    color="token_type",
                    barmode="group",
                    title="Observed model token usage",
                ),
                use_container_width=True,
            )
        else:
            st.info("No model token usage has been recorded.")

        if metrics["estimated_api_cost_usd"] is None:
            st.info(
                "Estimated API cost is unavailable: live token usage and verified "
                "per-model pricing must both be present."
            )
        else:
            st.metric(
                "Estimated API cost (USD)",
                f"${metrics['estimated_api_cost_usd']:.8f}",
            )
        cost_rows = frame[
            pd.to_numeric(frame["estimated_api_cost_usd"], errors="coerce").notna()
        ]
        if not cost_rows.empty:
            cost_by_model = cost_rows.groupby("model_name", dropna=False)[
                "estimated_api_cost_usd"
            ].sum().reset_index()
            st.plotly_chart(
                px.bar(
                    cost_by_model,
                    x="model_name",
                    y="estimated_api_cost_usd",
                    title="Estimated API cost by model (configured prices only)",
                ),
                use_container_width=True,
            )
        error_counts = frame[
            frame["error_category"].notna()
            & ~frame["request_status"].isin(["abstained", "blocked"])
        ].groupby("error_category").size().reset_index(name="requests")
        if not error_counts.empty:
            st.plotly_chart(
                px.bar(error_counts, x="error_category", y="requests",
                       title="Error category breakdown"),
                use_container_width=True,
            )
        st.metric("Security rejection events", metrics["security_rejections"])
        st.metric("Requests with retries", metrics["requests_with_retries"])
        st.caption(
            "Latency mean / median / P95 (ms): "
            f"{metrics['mean_latency_ms']} / {metrics['median_latency_ms']} / "
            f"{metrics['p95_latency_ms']}"
        )

    st.subheader("Searchable trace details")
    query = st.text_input("Filter by trace ID, route, status, model, or error category")
    trace_frame = pd.DataFrame(filtered)
    if not trace_frame.empty and query:
        searchable = trace_frame.fillna("").astype(str).agg(" ".join, axis=1)
        trace_frame = trace_frame[searchable.str.contains(query, case=False, regex=False)]
    visible_columns = [
        column
        for column in (
            "timestamp_utc",
            "trace_id",
            "request_route",
            "answer_mode",
            "traffic_type",
            "request_status",
            "total_latency_ms",
            "model_name",
            "error_category",
            "security_rejected",
        )
        if column in trace_frame.columns
    ]
    st.dataframe(trace_frame[visible_columns], use_container_width=True, hide_index=True)
    if not trace_frame.empty:
        trace_ids = trace_frame["trace_id"].dropna().astype(str).tolist()
        if trace_ids:
            selected_trace_id = st.selectbox("Inspect a trace", trace_ids)
            selected_record = next(
                row for row in filtered if row.get("trace_id") == selected_trace_id
            )
            with st.expander("Trace event details"):
                st.json(selected_record)


def _render_assistant() -> None:
    st.caption(
        "This uses the existing local RAG assistant and approved deterministic SQL mappings. "
        "Offline mode requires no Gemini API key."
    )
    mode = st.radio(
        "Execution mode",
        ("offline", "llm"),
        format_func=lambda value: (
            "Offline (local)" if value == "offline" else "Gemini LLM (optional live request)"
        ),
        horizontal=True,
    )
    with st.form("retailiq_question_form"):
        question = st.text_area("Business question", height=100)
        submitted = st.form_submit_button("Ask RetailIQ")
    if not submitted:
        return
    try:
        observed_assistant = ObservedRAGAssistant(
            RAGAssistant(config=RAGConfig(project_root=ROOT)),
            OperationalLogger(_log_path()),
        )
        response = observed_assistant.answer(question, mode=mode)
    except (OSError, RuntimeError, ValueError) as error:
        st.error(f"Request failed ({type(error).__name__}).")
        return

    st.subheader("Answer")
    st.write(response.answer)
    first, second, third = st.columns(3)
    first.metric("Route", "SQL" if response.route == "nlqa" else response.route)
    second.metric("Answer mode", response.answer_mode)
    third.metric("Latency (ms)", response.latency_ms)
    st.code(f"Trace ID: {response.trace_id}")
    st.write(f"Status: **{response.status}**")
    if response.error:
        st.warning(response.error)
    if response.citations:
        st.subheader("Citations")
        for citation in response.citations:
            st.write(
                f"- {citation.source_document} — {citation.section} "
                f"({citation.source_type}: {citation.source_id})"
            )
    if response.stage_timings:
        st.subheader("Stage timings")
        st.dataframe(
            pd.DataFrame(
                [
                    {"stage": name, **timing.model_dump()}
                    for name, timing in response.stage_timings.items()
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )


def main() -> None:
    st.set_page_config(page_title="RetailIQ Monitor", layout="wide")
    st.title("RetailIQ Monitoring and Assistant")
    st.warning(
        "Local demonstration only. This assistant does not inherit Fabric RLS "
        "and is not production-secured."
    )
    dashboard, assistant = st.tabs(["Operations dashboard", "Assistant demo"])
    with dashboard:
        _render_dashboard()
    with assistant:
        _render_assistant()


if __name__ == "__main__":
    main()
