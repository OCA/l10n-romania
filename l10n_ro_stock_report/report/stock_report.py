# Copyright (C) 2020 NextERP Romania
# Copyright (C) 2020 Terrabit
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).
import logging

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from odoo.addons.l10n_ro_stock_account.models.stock_move import MOVE_TYPE

# Up to 18.0 the valued type of a report line came from the valuation layer
# (svl.l10n_ro_valued_type). Odoo 19 removed stock.valuation.layer and moved the
# valuation onto stock.move, so the same information is read from the stored
# stock.move.l10n_ro_move_type column. "indefinite" stays as the fallback for
# moves whose type could not be determined.
# The opening and closing balance rows are not movements, so they have no move
# type to read. They still need a valued type of their own: the sheet groups its
# rows by valued type, and leaving these NULL files both balances into the same
# empty-type bucket as the movements whose type is unknown. That bucket then
# shows an opening and a closing balance that differ with no movement in
# between - the movements being on the typed rows - which reads as a broken
# report even though every figure is right.
BALANCE_TYPE = [("initial", "Initial Balance"), ("final", "Final Balance")]

VALUED_TYPE = MOVE_TYPE + BALANCE_TYPE + [("indefinite", "Indefinite")]

# Movement rows take the valued type from the move; it is not an aggregate, so
# it has to appear in the GROUP BY of the in/out queries as well.
VALUED_TYPE_SQL = "COALESCE(sm.l10n_ro_move_type, 'indefinite')"

_logger = logging.getLogger(__name__)


class StorageSheet(models.TransientModel):
    _name = "l10n.ro.stock.storage.sheet"
    _description = "StorageSheet"

    # Filters fields, used for data computation

    location_id = fields.Many2one(
        "stock.location",
        domain="[('usage','=','internal')]",
    )

    product_ids = fields.Many2many(
        "product.product",
        string="Only for products",
        domain=[("is_storable", "=", True)],
        help="will show report only for this products.\
         If nothing selected will show only products that have moves in period",
    )

    products_with_move = fields.Boolean(default=False)

    date_from = fields.Date("Start Date", required=True, default=fields.Date.today)
    date_to = fields.Date("End Date", required=True, default=fields.Date.today)
    company_id = fields.Many2one(
        "res.company", string="Company", default=lambda self: self.env.company
    )

    one_product = fields.Boolean("One product per page")
    line_product_ids = fields.One2many(
        comodel_name="l10n.ro.stock.storage.sheet.line", inverse_name="report_id"
    )
    sublocation = fields.Boolean("Include Sublocations", default=True)
    detailed_locations = fields.Boolean("Detailed by locations", default=False)
    show_locations = fields.Boolean("Show location", default=False)
    location_ids = fields.Many2many(
        "stock.location", string="Only for locations", compute="_compute_location_ids"
    )

    @api.depends("sublocation", "location_id", "show_locations")
    def _compute_location_ids(self):
        # Archived locations keep the moves made while they were in use, so the
        # sheet has to include them; read the field with active_test=False too,
        # an x2many otherwise drops its archived records.
        if not self.location_id:
            self.location_ids = (
                self.env["stock.location"]
                .with_context(active_test=False)
                .search([("usage", "=", "internal")])
            )
        else:
            if self.sublocation:
                children_location = (
                    self.env["stock.location"]
                    .with_context(active_test=False)
                    .search([("id", "child_of", self.location_id.ids)])
                )
                self.location_ids = self.location_id + children_location
            else:
                self.location_ids = self.location_id

    def _get_report_base_filename(self):
        self.ensure_one()
        return "Stock Sheet %s" % (self.location_id.name or "")

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)

        today = fields.Date.context_today(self)
        today = fields.Date.from_string(today)

        from_date = today + relativedelta(day=1, months=0, days=0)
        to_date = today + relativedelta(day=1, months=1, days=-1)

        res["date_from"] = fields.Date.to_string(from_date)
        res["date_to"] = fields.Date.to_string(to_date)
        return res

    def get_products_with_move_sql(self, product_list=False):
        locations = self.with_context(active_test=False).location_ids
        moves = self._get_sql_moves()

        if product_list:
            query = f"""
                SELECT product_id
                FROM {moves} as sm
                WHERE
                        sm.product_id in %(product_list)s and
                        sm.state = 'done' AND
                        sm.company_id = %(company)s AND
                      (sm.location_id in %(locations)s OR
                      sm.location_dest_id in %(locations)s) AND
                      date_trunc('day',sm.date) >= %(date_from)s  AND
                      date_trunc('day',sm.date) <= %(date_to)s
                GROUP BY  product_id
                        """
        else:
            query = f"""
                SELECT product_id
                FROM {moves} as sm
                WHERE
                        sm.state = 'done' AND
                        sm.company_id = %(company)s AND
                      (sm.location_id in %(locations)s OR
                      sm.location_dest_id in %(locations)s) AND
                      date_trunc('day',sm.date) >= %(date_from)s  AND
                      date_trunc('day',sm.date) <= %(date_to)s
                GROUP BY  product_id
                        """
        params = {
            "date_from": fields.Date.to_string(self.date_from),
            "date_to": fields.Date.to_string(self.date_to),
            "locations": tuple(locations.ids),
            "product_list": tuple(product_list or []),
            "company": self.company_id.id,
        }
        # the only formatted part is the move rows from _get_sql_moves, SQL built
        # from column names and rendered by the ORM; every value is a parameter
        self.env.cr.execute(query, params=params)  # pylint: disable=sql-injection
        product_list = [r["product_id"] for r in self.env.cr.dictfetchall()]
        return product_list

    def get_products_with_move(self, product_list=False):
        if not product_list:
            product_list = []
        if product_list:
            locations = self.with_context(active_test=False).location_ids
            products_with_moves = (
                self.env["stock.move"]
                .with_context(active_test=False)
                .search(
                    [
                        ("state", "=", "done"),
                        ("date", "<=", self.date_to),
                        ("product_id", "in", product_list),
                        "|",
                        ("company_id", "=", self.company_id.id),
                        ("company_id", "=", False),
                        "|",
                        ("location_id", "in", locations.ids),
                        ("location_dest_id", "in", locations.ids),
                    ]
                )
                .mapped("product_id")
                .filtered(lambda p: p.is_storable)
            )
            product_list = products_with_moves.ids
        return product_list

    def do_compute_product(self):
        if self.product_ids:
            product_list = self.product_ids.ids
            all_products = False
        else:
            if self.products_with_move:
                product_list = self.get_products_with_move_sql()
                all_products = False
                if not product_list:
                    raise UserError(
                        self.env._(
                            "There are no stock movements in the selected period"
                        )
                    )
            else:
                product_list = [-1]  # dummy list
                all_products = True

        self.env["account.move.line"].check_access("read")

        lines = self.env["l10n.ro.stock.storage.sheet.line"].search(
            [("report_id", "=", self.id)]
        )
        lines.unlink()

        datetime_from = fields.Datetime.to_datetime(self.date_from)
        datetime_from = fields.Datetime.context_timestamp(self, datetime_from)
        datetime_from = datetime_from.replace(hour=0)
        datetime_from = datetime_from.astimezone(pytz.utc)

        datetime_to = fields.Datetime.to_datetime(self.date_to)
        datetime_to = fields.Datetime.context_timestamp(self, datetime_to)
        datetime_to = datetime_to.replace(hour=23, minute=59, second=59)
        datetime_to = datetime_to.astimezone(pytz.utc)

        report_locations = self.with_context(active_test=False).location_ids
        if self.detailed_locations:
            all_locations = report_locations
        else:
            all_locations = self.location_id or report_locations[0]
            locations = report_locations

        for location in all_locations:
            if self.detailed_locations:
                locations = location
            params = {
                "report": self.id,
                "location": location.id,
                "locations": tuple(locations.ids),
                "product": tuple(product_list),
                "all_products": all_products,
                "company": self.company_id.id,
                "date_from": fields.Date.to_string(self.date_from),
                "date_to": fields.Date.to_string(self.date_to),
                "datetime_from": fields.Datetime.to_string(datetime_from),
                "datetime_to": fields.Datetime.to_string(datetime_to),
                "tz": self.env.context.get("tz") or self.env.user.tz or "UTC",
            }
            _logger.debug("start query_select_sold_init %s", location.name)
            # defalcare sold initial pe preturi
            query_select_sold_init = self._get_sql_select_sold_init()

            params.update({"reference": "INITIAL"})
            self.env.cr.execute(query_select_sold_init, params=params)
            # res = self.env.cr.dictfetchall()
            # self.env["l10n.ro.stock.storage.sheet.line"].create(res)
            _logger.debug("start query_select_sold_final %s", location.name)
            query_select_sold_final = self._get_sql_select_sold_final()

            params.update({"reference": "FINAL"})
            self.env.cr.execute(query_select_sold_final, params=params)
            # res = self.env.cr.dictfetchall()
            # self.env["l10n.ro.stock.storage.sheet.line"].create(res)
            _logger.debug("start query_in %s", location.name)
            query_in = self._get_sql_select_in()
            self.env.cr.execute(query_in, params=params)
            # res = self.env.cr.dictfetchall()
            # self.env["l10n.ro.stock.storage.sheet.line"].create(res)
            _logger.debug("start query_out %s", location.name)
            query_out = self._get_sql_select_out()
            self.env.cr.execute(query_out, params=params)
            # res = self.env.cr.dictfetchall()
            # self.line_product_ids.create(res)
        _logger.debug("end select ")

    def _get_sql_moves(self):
        """Done-move rows the sheet adds up, one per move line.

        The locations and the quantity of a move can differ from those of its
        lines: a move recorded on a parent location whose lines put the goods in
        a sublocation, or a move in a unit (mm) other than the product's (m).
        Summing the move fields then leaves one location negative and another
        positive, and mixes units. Each line keeps its own locations, its
        quantity in the product unit and the share of the move value matching
        that quantity. Stock only changes through move lines, so a move without
        quantity on its lines (a value-only move) keeps its locations and value
        with a zero quantity.

        Each row carries the valuation account of the product today on the
        destination (account_in) and on the source (account_out) location, see
        _get_sql_valuation_account.

        Returned as a derived table exposing the stock.move columns the queries
        read, to be used in place of ``stock_move``.
        """
        account_in = self._get_sql_valuation_account("dest")
        account_out = self._get_sql_valuation_account("src")
        return f"""(
            SELECT sm.id, sm.product_id, sm.state, sm.company_id, sm.date,
                   sm.reference, sm.picking_id, sm.l10n_ro_move_type,
                   ml.location_id, ml.location_dest_id,
                   ml.quantity_product_uom AS quantity,
                   sm.value * ml.quantity_product_uom / (
                       SELECT SUM(line.quantity_product_uom)
                       FROM stock_move_line line
                       WHERE line.move_id = sm.id
                           AND line.quantity_product_uom != 0) AS value,
                   {account_in} AS account_in,
                   {account_out} AS account_out
            FROM stock_move sm
                JOIN stock_move_line ml ON ml.move_id = sm.id
                JOIN product_product prod ON prod.id = sm.product_id
                JOIN product_template tmpl ON tmpl.id = prod.product_tmpl_id
                JOIN product_category categ ON categ.id = tmpl.categ_id
                JOIN stock_location src ON src.id = ml.location_id
                JOIN stock_location dest ON dest.id = ml.location_dest_id
            WHERE ml.quantity_product_uom != 0
            UNION ALL
            SELECT sm.id, sm.product_id, sm.state, sm.company_id, sm.date,
                   sm.reference, sm.picking_id, sm.l10n_ro_move_type,
                   sm.location_id, sm.location_dest_id,
                   0 AS quantity,
                   sm.value,
                   {account_in} AS account_in,
                   {account_out} AS account_out
            FROM stock_move sm
                JOIN product_product prod ON prod.id = sm.product_id
                JOIN product_template tmpl ON tmpl.id = prod.product_tmpl_id
                JOIN product_category categ ON categ.id = tmpl.categ_id
                JOIN stock_location src ON src.id = sm.location_id
                JOIN stock_location dest ON dest.id = sm.location_dest_id
            WHERE NOT EXISTS (
                SELECT 1 FROM stock_move_line line
                WHERE line.move_id = sm.id AND line.quantity_product_uom != 0)
        )"""

    def _get_sql_valuation_account(self, location_alias):
        """Valuation account the product has today on a location, as SQL text.

        Same order as the move account in l10n_ro_stock_account: the location
        account when the category allows it, then the product account, then
        the category account, read with the current settings. The account
        stored on a move keeps the category the product had when it was done,
        so after a category change the stock entered on the old account and
        left from the new one: the old account stayed positive and the new one
        negative, while the balance sheet carries it all on the new account.
        """
        env = self.sudo().with_company(self.company_id).env
        sql = SQL(
            "COALESCE(CASE WHEN categ.l10n_ro_stock_account_change"
            " THEN %s END, %s, %s)",
            env["stock.location"]._field_to_sql(
                location_alias, "l10n_ro_property_stock_valuation_account_id"
            ),
            env["product.template"]._field_to_sql(
                "tmpl", "l10n_ro_property_stock_valuation_account_id"
            ),
            env["product.category"]._field_to_sql(
                "categ", "property_stock_valuation_account_id"
            ),
        )
        # inlined into queries that take named parameters: keep any % literal
        return self.env.cr.mogrify(sql.code, sql.params).decode().replace("%", "%%")

    def _get_lot_fields(self):
        # In v19 we aggregate by move only; lot breakdown is disabled to avoid
        # dependencies on move lines or SVL. Keep empty to simplify queries.
        field = ""
        select = ""
        join = ""
        group = ""
        return field, select, join, group

    def _get_sql_select_sold_init(self):
        field, select, join, group = self._get_lot_fields()
        moves = self._get_sql_moves()
        sql = f"""
         insert into l10n_ro_stock_storage_sheet_line
          (report_id, product_id, amount_initial, quantity_initial,
           account_id, date_time, date, reference, document,
           location_id, valued_type, categ_id {field})

        select * from(
            SELECT %(report)s as report_id, x.product_id as product_id,
                COALESCE(sum(x.amount), 0) as amount_initial,
                COALESCE(sum(x.quantity), 0) as quantity_initial,
                x.account_id as account_id,
                %(datetime_from)s::timestamp without time zone  as date_time,
                %(date_from)s::date as date,
                %(reference)s as reference,
                %(reference)s as document,
                %(location)s as location_id,
                'initial' as valued_type,
                x.categ_id as categ_id
                {select}
            from (
                SELECT sm.product_id, pt.categ_id,
                       sm.value as amount,
                       sm.quantity as quantity,
                       sm.account_in as account_id
                from {moves} as sm
                    left join product_product prod on prod.id = sm.product_id
                    left join product_template pt on pt.id = prod.product_tmpl_id
                    {join}
                where
                    sm.state = 'done' AND
                    sm.company_id = %(company)s AND
                    ( %(all_products)s  or sm.product_id in %(product)s ) AND
                    sm.date <  %(datetime_from)s AND
                    sm.location_dest_id in %(locations)s
                UNION ALL
                SELECT sm.product_id, pt.categ_id,
                       -sm.value as amount,
                       -sm.quantity as quantity,
                       sm.account_out as account_id
                from {moves} as sm
                    left join product_product prod on prod.id = sm.product_id
                    left join product_template pt on pt.id = prod.product_tmpl_id
                    {join}
                where
                    sm.state = 'done' AND
                    sm.company_id = %(company)s AND
                    ( %(all_products)s  or sm.product_id in %(product)s ) AND
                    sm.date <  %(datetime_from)s AND
                    sm.location_id in %(locations)s
            ) as x
            GROUP BY x.product_id, x.categ_id, x.account_id {group})
        a --where a.amount_initial!=0 and a.quantity_initial!=0
            """
        return sql

    def _get_sql_select_sold_final(self):
        field, select, join, group = self._get_lot_fields()
        moves = self._get_sql_moves()

        sql = f"""
        insert into l10n_ro_stock_storage_sheet_line
          (report_id, product_id, amount_final, quantity_final,
           account_id, date_time, date, reference, document,
           location_id, valued_type, categ_id {field})
        select * from(
            SELECT %(report)s as report_id, x.product_id as product_id,
                COALESCE(sum(x.amount), 0) as amount_final,
                COALESCE(sum(x.quantity), 0) as quantity_final,

                x.account_id as account_id,
                %(datetime_to)s::timestamp without time zone as date_time,
                %(date_to)s::date as date,
                %(reference)s as reference,
                %(reference)s as document,
                %(location)s as location_id,
                'final' as valued_type,
                x.categ_id as categ_id
                {select}
            from (
                SELECT sm.product_id, pt.categ_id,
                       sm.value as amount,
                       sm.quantity as quantity,
                       sm.account_in as account_id
                from {moves} as sm
                    left join product_product prod on prod.id = sm.product_id
                    left join product_template pt on pt.id = prod.product_tmpl_id
                    {join}
                where
                    sm.state = 'done' AND
                    sm.company_id = %(company)s AND
                    ( %(all_products)s  or sm.product_id in %(product)s ) AND
                    sm.date <=  %(datetime_to)s AND
                    sm.location_dest_id in %(locations)s
                UNION ALL
                SELECT sm.product_id, pt.categ_id,
                       -sm.value as amount,
                       -sm.quantity as quantity,
                       sm.account_out as account_id
                from {moves} as sm
                    left join product_product prod on prod.id = sm.product_id
                    left join product_template pt on pt.id = prod.product_tmpl_id
                    {join}
                where
                    sm.state = 'done' AND
                    sm.company_id = %(company)s AND
                    ( %(all_products)s  or sm.product_id in %(product)s ) AND
                    sm.date <=  %(datetime_to)s AND
                    sm.location_id in %(locations)s
            ) as x
            GROUP BY x.product_id, x.categ_id, x.account_id {group})
        a
            """
        return sql

    def _get_sql_select_in(self):
        field, select, join, group = self._get_lot_fields()
        moves = self._get_sql_moves()

        sql = f"""
        insert into l10n_ro_stock_storage_sheet_line
        (report_id, product_id, amount_in, quantity_in, unit_price_in,
        account_id, invoice_id, date_time, date, reference, location_id,
        partner_id, document, valued_type, categ_id {field})

        SELECT
            %(report)s as report_id,
            sm.product_id as product_id,
            COALESCE(sum(sm.value),0) as amount_in,
            COALESCE(ROUND(sum(sm.quantity), 5), 0) as quantity_in,
            CASE
                WHEN ROUND(COALESCE(sum(sm.quantity), 0), 5) != 0
                    THEN COALESCE(sum(sm.value),0) / NULLIF(sum(sm.quantity),0)
                ELSE 0
            END as unit_price_in,
            sm.account_in as account_id,
            NULL::int as invoice_id,
            sm.date as date_time,
            date_trunc('day', sm.date at time zone 'utc' at time zone %(tz)s) as date,
            sm.reference,
            %(location)s as location_id,
            sp.partner_id,
            sm.reference as document,
            {VALUED_TYPE_SQL} as valued_type,
            pt.categ_id as categ_id
            {select}

        FROM {moves} sm
            LEFT JOIN product_product prod ON prod.id = sm.product_id
            LEFT JOIN product_template pt ON pt.id = prod.product_tmpl_id
            LEFT JOIN stock_picking sp ON sm.picking_id = sp.id
            {join}

        WHERE
            sm.state = 'done' AND
            sm.company_id = %(company)s AND
            ( %(all_products)s OR sm.product_id in %(product)s ) AND
            sm.date >= %(datetime_from)s AND sm.date <= %(datetime_to)s AND
            sm.location_dest_id in %(locations)s AND
            sm.account_in IS NOT NULL AND
            NOT (sm.location_id in %(locations)s AND
                 sm.account_in IS NOT DISTINCT FROM sm.account_out)

        GROUP BY sm.product_id, sm.date, sm.reference,
                sp.partner_id, sm.account_in,
                {VALUED_TYPE_SQL},
                pt.categ_id {group}
        """
        return sql

    def _get_sql_select_out(self):
        field, select, join, group = self._get_lot_fields()
        moves = self._get_sql_moves()

        sql = f"""
        insert into l10n_ro_stock_storage_sheet_line
        (report_id, product_id, amount_out, quantity_out, unit_price_out,
        account_id, invoice_id, date_time, date, reference, location_id,
        partner_id, document, valued_type, categ_id {field})

        SELECT
            %(report)s as report_id,
            sm.product_id as product_id,
            COALESCE(sum(sm.value),0) as amount_out,
            COALESCE(ROUND(sum(sm.quantity), 5), 0) as quantity_out,
            CASE
                WHEN ROUND(COALESCE(sum(sm.quantity), 0), 5) != 0
                    THEN COALESCE(sum(sm.value),0) / NULLIF(sum(sm.quantity),0)
                ELSE 0
            END as unit_price_out,
            sm.account_out as account_id,
            NULL::int as invoice_id,
            sm.date as date_time,
            date_trunc('day', sm.date at time zone 'utc' at time zone %(tz)s) as date,
            sm.reference as reference,
            %(location)s as location_id,
            sp.partner_id,
            sm.reference as document,
            {VALUED_TYPE_SQL} as valued_type,
            pt.categ_id as categ_id
            {select}

        FROM {moves} sm
            LEFT JOIN product_product prod ON prod.id = sm.product_id
            LEFT JOIN product_template pt ON pt.id = prod.product_tmpl_id
            LEFT JOIN stock_picking sp ON sm.picking_id = sp.id
            {join}

        WHERE
            sm.state = 'done' AND
            sm.company_id = %(company)s AND
            ( %(all_products)s OR sm.product_id in %(product)s ) AND
            sm.date >= %(datetime_from)s AND sm.date <= %(datetime_to)s AND
            sm.location_id in %(locations)s AND
            sm.account_out IS NOT NULL AND
            NOT (sm.location_dest_id in %(locations)s AND
                 sm.account_in IS NOT DISTINCT FROM sm.account_out)

        GROUP BY sm.product_id, sm.date, sm.reference,
                sp.partner_id, sm.account_out,
                {VALUED_TYPE_SQL},
                pt.categ_id {group}
        """
        return sql

    def get_report_products(self):
        self.ensure_one()
        if self.product_ids:
            product_list = self.product_ids.ids
            all_products = False
        else:
            domain = [
                ("is_storable", "=", True),
                "|",
                ("company_id", "=", self.company_id.id),
                ("company_id", "=", False),
            ]
            product_list = (
                self.env["product.product"]
                .with_context(active_test=False)
                .search(domain)
                .ids
            )
            all_products = True
        if self.products_with_move:
            product_list = self.get_products_with_move_sql(product_list)
            all_products = False
            if not product_list:
                raise UserError(
                    self.env._("There are no stock movements in the selected period")
                )
        return product_list, all_products

    def get_found_products(self):
        self.ensure_one()
        product_list, _all_products = self.get_report_products()
        return (
            self.env["product.product"]
            .with_context(active_test=False)
            .browse(product_list)
        )

    def button_show_sheet(self):
        self.do_compute_product()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "l10n_ro_stock_report.action_sheet_stock_report_line"
        )

        action["display_name"] = "{} {} ({}-{})".format(
            action["name"],
            self.location_id.name or self.env._("All Locations"),
            self.date_from,
            self.date_to,
        )
        action["domain"] = [("report_id", "=", self.id)]
        action["context"] = {"active_id": self.id}

        action["target"] = "main"
        return action

    def button_show_sheet_pdf(self):
        self.do_compute_product()
        return self.print_pdf()

    def print_pdf(self):
        if self.one_product:
            action_report_storage_sheet = self.env.ref(
                "l10n_ro_stock_report.action_report_storage_sheet"
            )
        else:
            action_report_storage_sheet = self.env.ref(
                "l10n_ro_stock_report.action_report_storage_sheet_all"
            )
        return action_report_storage_sheet.report_action(self, config=False)


class StorageSheetLine(models.TransientModel):
    _name = "l10n.ro.stock.storage.sheet.line"
    _description = "StorageSheetLine"
    _order = "report_id, product_id, date_time"
    _rec_name = "product_id"

    report_id = fields.Many2one(
        "l10n.ro.stock.storage.sheet", index=True, ondelete="cascade"
    )
    product_id = fields.Many2one("product.product", string="Product", index=True)
    amount_initial = fields.Monetary(
        currency_field="currency_id", string="Initial Amount", default=0.0
    )
    quantity_initial = fields.Float(
        digits="Product Unit of Measure", string="Initial Quantity", default=0.0
    )
    amount_in = fields.Monetary(
        currency_field="currency_id", string="Input Amount", default=0.0
    )
    quantity_in = fields.Float(
        digits="Product Unit of Measure", string="Input Quantity", default=0.0
    )
    unit_price_in = fields.Monetary(
        currency_field="currency_id",
        string="Price Unit In",
        default=0.0,
        aggregator="avg",
    )
    amount_out = fields.Monetary(
        currency_field="currency_id", default=0.0, string="Output Amount"
    )
    quantity_out = fields.Float(
        digits="Product Unit of Measure", string="Output Quantity", default=0.0
    )
    unit_price_out = fields.Monetary(
        currency_field="currency_id",
        string="Price Unit Out",
        default=0.0,
        aggregator="avg",
    )
    amount_final = fields.Monetary(
        currency_field="currency_id", default=0.0, string="Final Amount"
    )
    quantity_final = fields.Float(
        digits="Product Unit of Measure", string="Final Quantity", default=0.0
    )
    date_time = fields.Datetime(string="Datetime")
    date = fields.Date()
    reference = fields.Char()
    partner_id = fields.Many2one("res.partner", index=True)
    currency_id = fields.Many2one(
        "res.currency",
        string="Currency",
        default=lambda self: self.env.company.currency_id,
        index=True,
    )
    categ_id = fields.Many2one("product.category", index=True)
    serial_number = fields.Many2one("stock.lot", index=True)
    account_id = fields.Many2one("account.account", index=True)
    location_id = fields.Many2one("stock.location", index=True)
    invoice_id = fields.Many2one("account.move", index=True)
    valued_type = fields.Selection(VALUED_TYPE)
    document = fields.Char()
