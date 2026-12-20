# Data quality rules

The implemented ingestion validation requires expected source columns and
non-null required values, unique primary keys, valid dates, positive
quantities, and valid foreign keys to accepted parent records.

Sales gross amount must equal quantity multiplied by unit price. A return
refund must equal returned quantity multiplied by the original sale price.
Return quantity cannot exceed the purchased quantity; return date cannot
precede sale date; customer join date cannot follow sale date; and product
unit cost must be below selling price.

Money is checked using decimal-safe arithmetic. Rejected source records are
counted once per record even if more than one validation rule fails, and are
written to the local quarantine output with their failed rules and run
provenance.
