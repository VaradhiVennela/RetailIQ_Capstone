{% macro money_decimal(expression) -%}
cast({{ expression }} as decimal(18, 2))
{%- endmacro %}
