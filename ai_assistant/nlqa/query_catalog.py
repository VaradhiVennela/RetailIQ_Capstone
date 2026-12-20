"""Approved read-only DuckDB query templates for business Q&A."""

import re
from dataclasses import dataclass
from typing import Any

from ai_assistant.nlqa.errors import QuerySelectionError


@dataclass(frozen=True)
class QueryTemplate:
    query_id: str
    description: str
    sql: str
    parameters: dict[str, dict[str, Any]]

    def public_definition(self) -> dict[str, Any]:
        """Return selection guidance without exposing SQL to the LLM."""
        return {
            "query_id": self.query_id,
            "description": self.description,
            "parameters": self.parameters,
        }


QUERY_CATALOG: dict[str, QueryTemplate] = {
    "gross_revenue_total": QueryTemplate(
        "gross_revenue_total",
        "Lifetime gross sales revenue on transaction dates.",
        """
        select sum(gross_revenue)::decimal(18, 2) as gross_revenue
        from main.fact_sales
        """,
        {},
    ),
    "refunds_total": QueryTemplate(
        "refunds_total",
        "Total refunds by return event date across the complete dataset.",
        """
        select sum(refund_amount)::decimal(18, 2) as total_refunds
        from main.fact_returns
        """,
        {},
    ),
    "net_revenue_lifetime": QueryTemplate(
        "net_revenue_lifetime",
        "Lifetime gross revenue minus lifetime refunds; not a period allocation.",
        """
        select net_revenue_lifetime::decimal(18, 2) as net_revenue
        from main.mart_revenue_summary
        """,
        {},
    ),
    "sales_transaction_count": QueryTemplate(
        "sales_transaction_count",
        "Count of sale transactions.",
        "select count(*)::bigint as sale_count from main.fact_sales",
        {},
    ),
    "unique_purchasing_customers": QueryTemplate(
        "unique_purchasing_customers",
        "Count of distinct customers with at least one sale.",
        """
        select count(distinct customer_key)::bigint as customer_count
        from main.fact_sales
        """,
        {},
    ),
    "top_customer_by_gross_revenue": QueryTemplate(
        "top_customer_by_gross_revenue",
        "Customer with the highest lifetime gross sales revenue.",
        """
        select
            customer.customer_id,
            customer.customer_segment,
            sum(sale.gross_revenue)::decimal(18, 2) as gross_revenue
        from main.fact_sales as sale
        inner join main.dim_customer as customer
            on sale.customer_key = customer.customer_key
        group by customer.customer_id, customer.customer_segment
        order by gross_revenue desc, customer.customer_id
        limit 1
        """,
        {},
    ),
    "top_product_by_gross_revenue": QueryTemplate(
        "top_product_by_gross_revenue",
        "Product with the highest transaction-date gross revenue.",
        """
        select product_id, product_name, gross_revenue_transaction_date
        from main.mart_product_performance
        order by gross_revenue_transaction_date desc, product_id
        limit 1
        """,
        {},
    ),
    "top_product_by_gross_profit": QueryTemplate(
        "top_product_by_gross_profit",
        "Product with the highest gross profit before returns.",
        """
        select product_id, product_name, gross_profit_before_returns
        from main.mart_product_performance
        order by gross_profit_before_returns desc, product_id
        limit 1
        """,
        {},
    ),
    "top_region_by_gross_revenue": QueryTemplate(
        "top_region_by_gross_revenue",
        "Region with the highest gross revenue on transaction dates.",
        """
        select region, gross_revenue_transaction_date
        from main.mart_regional_sales
        order by gross_revenue_transaction_date desc, region
        limit 1
        """,
        {},
    ),
    "gross_revenue_by_region": QueryTemplate(
        "gross_revenue_by_region",
        "Gross revenue on transaction dates for one named region.",
        """
        select
            customer.region,
            sum(sale.gross_revenue)::decimal(18, 2) as gross_revenue
        from main.fact_sales as sale
        inner join main.dim_customer as customer
            on sale.customer_key = customer.customer_key
        where customer.region = ?
        group by customer.region
        """,
        {
            "region": {
                "type": "string",
                "allowed_values": ["Central", "East", "North", "South", "West"],
            }
        },
    ),
    "total_units_sold": QueryTemplate(
        "total_units_sold",
        "Total number of product units sold.",
        "select sum(quantity)::bigint as total_sales_quantity from main.fact_sales",
        {},
    ),
    "total_units_returned": QueryTemplate(
        "total_units_returned",
        "Total number of units returned.",
        """
        select sum(return_quantity)::bigint as total_returned_quantity
        from main.fact_returns
        """,
        {},
    ),
    "overall_return_rate_by_quantity": QueryTemplate(
        "overall_return_rate_by_quantity",
        "Lifetime returned units divided by lifetime units sold.",
        """
        select return_rate_by_quantity
        from main.mart_revenue_summary
        """,
        {},
    ),
    "monthly_gross_revenue": QueryTemplate(
        "monthly_gross_revenue",
        "Gross revenue for a month based on the sale transaction date.",
        """
        select
            gross_revenue::decimal(18, 2) as gross_revenue,
            reporting_basis
        from main.mart_monthly_sales
        where period_start_date = cast(? || '-01' as date)
          and reporting_basis = 'transaction_date'
        """,
        {"month": {"type": "string", "format": "YYYY-MM"}},
    ),
    "monthly_refunds": QueryTemplate(
        "monthly_refunds",
        "Refunds for a month based on the return event date.",
        """
        select
            total_refunds::decimal(18, 2) as total_refunds,
            reporting_basis
        from main.mart_monthly_sales
        where period_start_date = cast(? || '-01' as date)
          and reporting_basis = 'return_date'
        """,
        {"month": {"type": "string", "format": "YYYY-MM"}},
    ),
}

MUTATION_KEYWORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|truncate|"
    r"attach|detach|copy|call|export|import|install|load|pragma|set|"
    r"begin|commit|rollback|grant|revoke|vacuum|checkpoint)\b",
    re.IGNORECASE,
)


def validate_read_only_sql(sql: str) -> None:
    """Reject non-SELECT or multi-statement SQL before it reaches DuckDB."""
    statement = sql.strip()
    if not statement:
        raise QuerySelectionError("Empty SQL templates are not permitted.")
    if ";" in statement:
        raise QuerySelectionError("Multi-statement SQL is not permitted.")
    if not re.match(r"^(select|with)\b", statement, re.IGNORECASE):
        raise QuerySelectionError("Only SELECT query templates are permitted.")
    if MUTATION_KEYWORDS.search(statement):
        raise QuerySelectionError("Mutation and administrative SQL are not permitted.")


def validate_selection(
    query_id: str,
    parameters: dict[str, Any],
) -> tuple[QueryTemplate, tuple[str, ...]]:
    """Validate a model selection and convert it into ordered bind parameters."""
    if not isinstance(query_id, str):
        raise QuerySelectionError("Query ID must be a string.")
    template = QUERY_CATALOG.get(query_id)
    if template is None:
        raise QuerySelectionError(f"Unknown approved query ID: {query_id!r}.")
    if not isinstance(parameters, dict):
        raise QuerySelectionError("Query parameters must be an object.")
    expected_names = set(template.parameters)
    actual_names = set(parameters)
    if actual_names != expected_names:
        raise QuerySelectionError(
            "Query parameter names do not match the approved template "
            f"(expected {sorted(expected_names)}, received {sorted(actual_names)})."
        )

    values: list[str] = []
    for name, specification in template.parameters.items():
        value = parameters[name]
        if not isinstance(value, str):
            raise QuerySelectionError(f"Parameter {name!r} must be a string.")
        if "allowed_values" in specification:
            allowed = specification["allowed_values"]
            matching = next(
                (item for item in allowed if item.casefold() == value.casefold()),
                None,
            )
            if matching is None:
                raise QuerySelectionError(
                    f"Parameter {name!r} must be one of {allowed}."
                )
            value = matching
        if specification.get("format") == "YYYY-MM" and not re.fullmatch(
            r"2025-(0[1-9]|1[0-2])", value
        ):
            raise QuerySelectionError(
                f"Parameter {name!r} must be a month from 2025 in YYYY-MM format."
            )
        values.append(value)
    validate_read_only_sql(template.sql)
    return template, tuple(values)
