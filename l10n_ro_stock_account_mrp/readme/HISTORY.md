## 19.0.1.2.0

- The overrides of `_get_last_in` and `_get_kit_value_per_unit` are removed:
  Odoo (sale_mrp, "compute the cost of kits per component") no longer returns
  the price of a kit as the unit price of its component moves. The test of
  the component cost after a kit return is kept.
