# Product catalogue

## Synthetic catalogue

The project creates a synthetic product dimension with generated product
identifiers, names, and category labels. Unit selling prices and unit costs
are synthetic monetary values. In the baseline data, each product's cost is
below its selling price.

## Interpretation

`dim_product` is the current-state product dimension; it has one row per
product key. Product performance measures join to that dimension at product
grain. No supplier, inventory balance, real barcode, or real-world catalogue
is represented.
