"""Deterministic routing to the existing approved NLQA query catalogue."""

import re
from dataclasses import dataclass
from typing import Literal

from ai_assistant.nlqa.query_catalog import QUERY_CATALOG

_DEFINITION_PATTERN = re.compile(
    r"\b(define|definition|meaning|mean|explain|describe|calculated|formula|"
    r"documented|metric|measure)\b",
    re.IGNORECASE,
)
_KNOWLEDGE_INTENT_PATTERN = re.compile(
    r"\b(which|what)\s+(?:calendar\s+)?date\b|\bwhen\b|"
    r"\bhow\s+(?:does|do|is|are|should)\b|"
    r"\bwhat\s+(?:is|are)\s+(?:a|an)\b|"
    r"\brestock\w*\b|"
    r"\b(policy|procedure|workflow|guideline|steps?)\b",
    re.IGNORECASE,
)
_ANALYTICAL_INTENT_PATTERN = re.compile(
    r"\b(how much|how many|total|amount|revenue|sales|refunds?|profit|"
    r"return rate|transactions?|orders?|count|number of|units|quantity|"
    r"monthly|top[- ]performing|highest|best[- ]selling)\b",
    re.IGNORECASE,
)
_MONTH_PATTERN = re.compile(r"\b(2025-(?:0[1-9]|1[0-2]))\b")
_REGION_PATTERN = re.compile(
    r"\b(?:in|for|from|within)\s+(central|east|north|south|west)\b",
    re.IGNORECASE,
)
_UNSUPPORTED_PERIOD_PATTERN = re.compile(
    r"\b(?:19|20)\d{2}\b|\b(last|this|previous|current)\s+"
    r"(month|quarter|year)\b|\b(january|february|march|april|may|june|"
    r"july|august|september|october|november|december)\b|"
    r"\b(first|second|third|fourth|q[1-4])\s+quarter\b",
    re.IGNORECASE,
)
_ANALYTICAL_FILTER_PATTERN = re.compile(
    r"\b(?:by|per|in|for|from|within)\s+([a-z][a-z0-9-]*)",
    re.IGNORECASE,
)
_NON_FILTER_VALUES = {
    "all",
    "complete",
    "data",
    "database",
    "dataset",
    "full",
    "lifetime",
    "our",
    "the",
}


@dataclass(frozen=True)
class RoutingDecision:
    route: Literal["knowledge", "nlqa", "unsupported"]
    query_id: str | None = None
    parameters: dict[str, str] | None = None
    reason: str | None = None


def route_question(question: str) -> RoutingDecision:
    """Select only exact supported analytical intents and catalogued parameters."""
    text = " ".join(question.split())
    lower = text.casefold()
    if _DEFINITION_PATTERN.search(lower) or _KNOWLEDGE_INTENT_PATTERN.search(lower):
        return RoutingDecision(route="knowledge")

    month = _MONTH_PATTERN.search(lower)
    if month and _REGION_PATTERN.search(lower):
        return RoutingDecision(
            route="unsupported",
            reason="The approved catalogue has no month-and-region query mapping.",
        )
    if month and "refund" in lower:
        return _decision("monthly_refunds", {"month": month.group(1)})
    if month and ("revenue" in lower or "sales" in lower):
        return _decision("monthly_gross_revenue", {"month": month.group(1)})

    if _UNSUPPORTED_PERIOD_PATTERN.search(lower):
        return RoutingDecision(
            route="unsupported",
            reason="The approved catalogue does not support the requested period.",
        )
    if re.search(r"\b(monthly|by month|per month)\b", lower) and re.search(
        r"\b(revenue|sales|refunds?|profit|return rate|units?|quantity)\b", lower
    ):
        return RoutingDecision(
            route="unsupported",
            reason="A month must be specified for a supported monthly query.",
        )
    region = _REGION_PATTERN.search(lower)
    if region and ("revenue" in lower or "sales" in lower):
        return _decision("gross_revenue_by_region", {"region": region.group(1).title()})

    if re.search(r"\b(top|highest|best[- ]selling)\b", lower):
        if "customer" in lower and ("revenue" in lower or "sales" in lower):
            return _decision("top_customer_by_gross_revenue")
        if "product" in lower and "profit" in lower:
            return _decision("top_product_by_gross_profit")
        if "product" in lower and ("revenue" in lower or "sales" in lower):
            return _decision("top_product_by_gross_revenue")
        if "region" in lower and ("revenue" in lower or "sales" in lower):
            return _decision("top_region_by_gross_revenue")

    filter_match = _ANALYTICAL_FILTER_PATTERN.search(lower)
    supported_quantity_rate = (
        filter_match is not None
        and filter_match.group(1) == "quantity"
        and "return rate" in lower
    )
    if (
        filter_match
        and filter_match.group(1) not in _NON_FILTER_VALUES
        and not supported_quantity_rate
        and re.search(r"\b(revenue|sales|refunds?|profit|return rate)\b", lower)
    ):
        return RoutingDecision(
            route="unsupported",
            reason="This filtered analytical breakdown has no approved query mapping.",
        )

    if re.search(r"\b(region|regional|product|customer|city|store)\b", lower) and (
        "revenue" in lower
        or "sales" in lower
        or "refund" in lower
        or "profit" in lower
    ):
        return RoutingDecision(
            route="unsupported",
            reason="This analytical breakdown has no approved deterministic query mapping.",
        )

    if "net revenue" in lower or "net sales" in lower:
        return _decision("net_revenue_lifetime")
    if "refund" in lower:
        return _decision("refunds_total")
    if "return rate" in lower:
        return _decision("overall_return_rate_by_quantity")
    if re.search(r"\b(units?|quantity)\b", lower) and re.search(
        r"\b(returned|returns)\b", lower
    ):
        return _decision("total_units_returned")
    if re.search(r"\b(units?|quantity)\b", lower) and re.search(
        r"\b(sold|sales|purchased)\b", lower
    ):
        return _decision("total_units_sold")
    if re.search(r"\b(how many|count|number of)\b", lower) and re.search(
        r"\b(transactions?|sales|orders?)\b", lower
    ):
        return _decision("sales_transaction_count")
    if re.search(r"\b(how many|count|number of)\b", lower) and "customer" in lower:
        return _decision("unique_purchasing_customers")
    if (
        re.search(r"\b(how much|what (?:is|was)|total|lifetime)\b", lower)
        and re.search(r"\b(revenue|gross sales|sales revenue)\b", lower)
    ):
        return _decision("gross_revenue_total")
    if _ANALYTICAL_INTENT_PATTERN.search(lower):
        return RoutingDecision(
            route="unsupported",
            reason="This analytical question has no deterministic approved query mapping.",
        )
    return RoutingDecision(route="knowledge")


def _decision(
    query_id: str,
    parameters: dict[str, str] | None = None,
) -> RoutingDecision:
    if query_id not in QUERY_CATALOG:
        raise ValueError(f"Router references an unapproved query ID: {query_id}")
    return RoutingDecision(
        route="nlqa", query_id=query_id, parameters=parameters or {}
    )
