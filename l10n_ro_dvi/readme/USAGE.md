DVI - Import Customs Declaration

For creating a DVi you must go to:

Accounting -\> Actions -\> DVI \* Create a new record \* Complete the
tax with VAT 19% deductible, invoices linked for this DVI \* Complete
the "Customs Duty Value" and "Customs Commission Value" \* Complete the
DVI lines quantity with the quantity declared \* Click on button "Post"
to validate the Customs declaration

At post, a landed cost is created to distribute the amounts to the
correct products and creating the account moves for the VAT paid.

You have the possibility to revert one declaration, which will create
new valuation layers with minus, and cancel the account move of the
inital landed cost.

For invoices in a foreign currency, set the **Customs Exchange Rate**
written on the DVI. It starts from the rate at the DVI date and is used
to compute the base and the VAT of the invoice lines, so they match the
amounts on the DVI instead of the invoice rate.

**Customs Paid By** chooses who is owed duty, commission and VAT: the
customs authority (446x/447x) or a customs broker paying in the name of
the company (462). Set the **Customs Partner** to have it on these lines,
so they can be reconciled with the bank payment. The **Accounts** tab
shows the debit and credit account of each amount; the credit accounts
can be changed on each DVI.

Each DVI line carries the NC (HS / Intrastat) code of the product, which
can be changed; the **Summary by NC Code** tab adds up quantity, base and
VAT per code, to check them against the DVI.
