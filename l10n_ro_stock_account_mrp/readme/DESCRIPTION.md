Glue module between `l10n_ro_stock_account` and `sale_mrp` / `mrp_account`.

It checks that the cost of a kit component stays its own unit value when a
customer return of a kit is the last incoming move and the FIFO stock gets
empty (e.g. a pack of 12 must not set the component cost to 12 x its price).
Odoo now prices the component moves of a kit per component, so the module
no longer overrides anything.
