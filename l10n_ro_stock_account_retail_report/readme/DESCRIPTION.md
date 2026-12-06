Reporting for the retail merchandise accounting of
`l10n_ro_stock_account_retail`.

## Retail stock

`l10n.ro.stock.retail.report` lists, per (warehouse, product), the
quantity on hand, its cost, the markup (378) and the deferred VAT (4428)
actually carried by that stock, and the retail value they add up to -
which is what account 371 holds.

The figures come from the markup ledger, so they are what is on the
accounts, not a recomputation from the current pricelist. A **To
Revalue** column shows the difference between the current shelf price
and what the stock carries: anything other than zero means a Proces
Verbal de Schimbare Pret is due for that product.

## Management report (14-3-14)

The Romanian stock management report (*raport de gestiune*, form
14-3-14) of a shop that keeps its stock at shelf price, VAT included.
For a shop and a period it prints the opening balance, the entries and
the exits document by document - receptions, transfers, price change
minutes, the daily POS sales (Z), returns, inventory differences - and
the closing balance. Under it, the retail accounts of the shop (371,
378, 4428) are compared with the general ledger, each ledger row on the
accounts its product actually hits, as mapped by the warehouse fiscal
position. The paper ends with the signatures of the storekeeper and of
accounting.

All amounts are read from the markup ledger, so the report states what
is on the accounts, not a recalculation from today's prices.

## Storage sheet

Retail columns on the Romanian storage sheet (fisa de magazie) are not
implemented yet; the module already depends on `l10n_ro_stock_report` so
they can be added here without moving anything.
