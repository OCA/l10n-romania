# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

# Every figure of the report is read from the retail markup ledger of
# `l10n_ro_stock_account_retail`, so the report says what is on 371/378/4428
# and does not recompute anything from today's pricelist. Price change
# minutes are ledger rows too (origin "price_change"), which is why the
# price change module is not needed here.
REPORT = "l10n_ro_stock_account_retail_report.action_report_retail_management"

ENTRY_KINDS = (
    "opening",
    "reception",
    "transfer_in",
    "customer_return",
    "pos_return",
    "inventory_gain",
    "price_increase",
    "correction_in",
)


class StockRetailManagementWizard(models.TransientModel):
    _name = "l10n.ro.stock.retail.management.wizard"
    _description = "Retail Management Report (14-3-14)"

    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Shop",
        required=True,
        domain="[('company_id', '=', company_id)]",
    )
    date_from = fields.Date(required=True, default=fields.Date.context_today)
    date_to = fields.Date(required=True, default=fields.Date.context_today)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise UserError(self.env._("The start date is after the end date."))

    def action_print(self):
        self.ensure_one()
        return self.env.ref(REPORT).report_action(self)

    # ------------------------------------------------------------------
    def _retail_locations(self, company, warehouse=None):
        domain = [("usage", "=", "internal"), ("company_id", "=", company.id)]
        if warehouse:
            domain.append(("warehouse_id", "=", warehouse.id))
        domain.append(("l10n_ro_retail", "=", True))
        return self.env["stock.location"].sudo().search(domain)

    def _ledger_lines(self):
        """The ledger rows of the shop up to the end date, with their document."""
        self.env["l10n.ro.retail.markup.line"].flush_model()
        # The till's session is on the picking only with point_of_sale
        # installed; without it no row is a POS sale.
        pos_session = (
            SQL("sp.pos_session_id")
            if "pos_session_id" in self.env["stock.picking"]._fields
            else SQL("NULL")
        )
        self.env.cr.execute(
            SQL(
                """
            SELECT ml.date, ml.origin_type, ml.reference, ml.quantity,
                   ml.cost, ml.markup, ml.vat,
                   COALESCE(ml.cost, 0) + COALESCE(ml.markup, 0)
                       + COALESCE(ml.vat, 0) AS retail_value,
                   sp.id AS picking_id, sp.name AS picking_name,
                   spt.code AS picking_code, %s AS pos_session_id,
                   rp.name AS partner_name, src.usage AS src_usage,
                   dst.usage AS dst_usage
              FROM l10n_ro_retail_markup_line ml
              LEFT JOIN stock_move sm ON sm.id = ml.move_id
              LEFT JOIN stock_picking sp ON sp.id = sm.picking_id
              LEFT JOIN stock_picking_type spt ON spt.id = sp.picking_type_id
              LEFT JOIN res_partner rp ON rp.id = sp.partner_id
              LEFT JOIN stock_location src ON src.id = sm.location_id
              LEFT JOIN stock_location dst ON dst.id = sm.location_dest_id
             WHERE ml.warehouse_id = %s AND ml.company_id = %s AND ml.date <= %s
             ORDER BY ml.date, ml.id
                """,
                pos_session,
                self.warehouse_id.id,
                self.company_id.id,
                self.date_to,
            )
        )
        return self.env.cr.dictfetchall()

    @staticmethod
    def _classify(row):
        """Which line of the report a ledger row belongs to.

        The sign of the shelf value decides entry or exit; the document
        decides the kind. Returns ``(kind, document key, document label)``.
        """
        value = row["retail_value"]
        qty = row["quantity"] or 0.0
        origin = row["origin_type"]
        ref = row["reference"] or ""
        if origin == "opening":
            return "opening", ("opening", ref), ref
        if origin == "price_change":
            kind = "price_increase" if value >= 0 else "price_decrease"
            return kind, (kind, ref), ref
        if origin != "move":
            kind = "correction_in" if value >= 0 else "correction_out"
            return kind, (kind, origin, ref), ref
        label = row["picking_name"] or ref
        if row["pos_session_id"]:
            if qty < 0:
                day = fields.Date.to_string(row["date"])
                return "pos_sale", ("pos_sale", day), day
            return "pos_return", ("pos_return", label), label
        code = row["picking_code"]
        if code == "incoming":
            kind = "reception" if qty > 0 else "supplier_return"
        elif code == "outgoing":
            kind = "customer_return" if qty > 0 else "delivery"
        elif code == "internal" or "transit" in (row["src_usage"], row["dst_usage"]):
            kind = "transfer_in" if qty > 0 else "transfer_out"
        elif "inventory" in (row["src_usage"], row["dst_usage"]):
            kind = "inventory_gain" if qty > 0 else "inventory_loss"
        else:
            kind = "correction_in" if value >= 0 else "correction_out"
        return kind, (kind, label), label

    def _kind_labels(self):
        return {
            "opening": self.env._("Retail opening balance"),
            "reception": self.env._("Reception (NIR)"),
            "transfer_in": self.env._("Transfer in"),
            "customer_return": self.env._("Customer return"),
            "pos_return": self.env._("POS refund"),
            "inventory_gain": self.env._("Inventory surplus"),
            "price_increase": self.env._("Price increase (PV)"),
            "correction_in": self.env._("Value correction"),
            "pos_sale": self.env._("POS sales (Z report)"),
            "delivery": self.env._("Delivery"),
            "transfer_out": self.env._("Transfer out"),
            "supplier_return": self.env._("Return to supplier"),
            "inventory_loss": self.env._("Inventory shortage"),
            "price_decrease": self.env._("Price decrease (PV)"),
            "correction_out": self.env._("Value correction"),
        }

    def _report_data(self):
        """Everything the paper prints, computed once."""
        self.ensure_one()
        currency = self.company_id.currency_id
        opening = 0.0
        documents = {}
        closing_split = defaultdict(float)
        for row in self._ledger_lines():
            for col in ("cost", "markup", "vat"):
                closing_split[col] += row[col] or 0.0
            if row["date"] < self.date_from:
                opening += row["retail_value"]
                continue
            kind, key, label = self._classify(row)
            doc = documents.setdefault(
                key,
                {
                    "kind": kind,
                    "date": row["date"],
                    "document": label,
                    "partner": row["partner_name"] or "",
                    "amount": 0.0,
                },
            )
            doc["date"] = max(doc["date"], row["date"])
            doc["amount"] += row["retail_value"]

        labels = self._kind_labels()
        entries, exits = [], []
        for doc in sorted(documents.values(), key=lambda d: (d["date"], d["document"])):
            if currency.is_zero(doc["amount"]):
                continue
            if doc["kind"] in ENTRY_KINDS:
                doc["label"] = labels[doc["kind"]]
                entries.append(doc)
            else:
                doc["label"] = labels[doc["kind"]]
                doc["amount"] = -doc["amount"]
                exits.append(doc)
        total_in = sum(d["amount"] for d in entries)
        total_out = sum(d["amount"] for d in exits)
        closing = opening + total_in - total_out
        ledger_closing = sum(closing_split.values())
        return {
            "opening": currency.round(opening),
            "entries": entries,
            "exits": exits,
            "total_in": currency.round(total_in),
            "total_out": currency.round(total_out),
            "closing": currency.round(closing),
            "ledger_closing": currency.round(ledger_closing),
            "reconciliation": self._reconciliation(closing_split),
        }

    def _reconciliation(self, shop_split):
        """Ledger against the general ledger for the accounts of the shop.

        An account is often shared by several shops (one 378 for the whole
        company): then the general ledger can only be compared with the
        ledger of every retail location booked on it, which is what the
        ``ledger`` column carries, and the row says so.
        """
        Location = self.env["stock.location"]
        resolvers = {
            "371": "_l10n_ro_get_stock_account",
            "378": "_l10n_ro_get_markup_account",
            "4428": "_l10n_ro_get_deferred_vat_account",
        }
        company = self.company_id
        all_locations = self._retail_locations(company)
        shop_locations = all_locations.filtered(
            lambda loc: loc.warehouse_id == self.warehouse_id
        )
        if not shop_locations:
            return []
        # Ledger split per location and product, up to the end date. The
        # account of a row is resolved for its own product: 371 has no
        # location or company default and comes from the product category
        # (mapped by the shop's fiscal position), so one shop can book
        # goods on 371.x and SGR deposits on 4629 - each row must count
        # only on the account its product actually hits.
        self.env.cr.execute(
            """
            SELECT location_id, product_id, SUM(cost), SUM(markup), SUM(vat)
              FROM l10n_ro_retail_markup_line
             WHERE company_id = %s AND date <= %s
             GROUP BY location_id, product_id
            """,
            (company.id, self.date_to),
        )
        ledger_rows = self.env.cr.fetchall()
        Product = self.env["product.product"]
        locations_by_id = {loc.id: loc.with_company(company) for loc in all_locations}
        shop_ids = set(shop_locations.ids)

        rows = []
        for code, method in resolvers.items():
            ledger_by_account = defaultdict(float)
            shops_by_account = defaultdict(set)
            for loc_id, product_id, cost, markup, vat in ledger_rows:
                loc = locations_by_id.get(loc_id)
                if not loc:
                    continue
                account = getattr(loc, method)(product=Product.browse(product_id))
                # Only the shop's own 371/378/4428 are reconciled. A product
                # whose category books its "stock" elsewhere - a packaging
                # deposit held on a liability account (4629), say - is not
                # retail stock, and its general ledger also carries the
                # deposits collected on sales, so comparing it is noise.
                if not account or not (account.code or "").startswith(code):
                    continue
                if code == "371":
                    amount = (cost or 0.0) + (markup or 0.0) + (vat or 0.0)
                elif code == "378":
                    amount = markup or 0.0
                else:
                    amount = vat or 0.0
                ledger_by_account[account] += amount
                shops_by_account[account].add(loc_id)
            accounts = self.env["account.account"].browse(
                [acc.id for acc, ids in shops_by_account.items() if ids & shop_ids]
            )
            for account in accounts:
                ledger = ledger_by_account[account]
                locations = Location.browse(shops_by_account[account])
                balance = sum(
                    self.env["account.move.line"]
                    .sudo()
                    .search(
                        [
                            ("account_id", "=", account.id),
                            ("company_id", "=", company.id),
                            ("parent_state", "=", "posted"),
                            ("date", "<=", self.date_to),
                        ]
                    )
                    .mapped("balance")
                )
                # 378 and 4428 are credit accounts: the ledger carries them
                # as positive amounts, the general ledger as negative ones.
                if code != "371":
                    balance = -balance
                currency = company.currency_id
                rows.append(
                    {
                        "code": code,
                        "account": account.display_name,
                        "shared": bool(locations - shop_locations),
                        "ledger": currency.round(ledger),
                        "balance": currency.round(balance),
                        "difference": currency.round(balance - ledger),
                    }
                )
        return rows
