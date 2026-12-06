# Copyright (C) 2025 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import logging

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class StockMove(models.Model):
    _name = "stock.move"
    _inherit = ("stock.move", "l10n.ro.mixin")

    def _inverse_value_manual(self):
        if self.env.context.get("l10n_ro_fifo_value"):
            return super(StockMove, self.sudo())._inverse_value_manual()
        return super()._inverse_value_manual()

    # Partial composite index that backs the per-location FIFO stack lookup
    # (_get_fifo_stack). Cuts ~200ms searches down to ~3-5ms on large
    # histories. Partial WHERE keeps it small.
    _fifo_stack_idx = models.Index(
        "(product_id, location_dest_id, date DESC, id DESC) "
        "WHERE state = 'done' AND is_in = TRUE"
    )
    # Partial index for the negative-stock compensation lookup
    # (_fifo_neg_apply_compensation). Only OUT moves with pending > 0
    # are indexed (typically << total moves).
    _fifo_neg_pending_idx = models.Index(
        "(product_id, location_id, company_id, date, id) "
        "WHERE fifo_neg_pending_qty > 0 AND state = 'done'"
    )

    fifo_neg_pending_qty = fields.Float(
        string="Negative Stock Pending Qty",
        copy=False,
        readonly=True,
        help="Quantity from a FIFO outgoing move that was valued at "
        "standard_price because the location stack was empty. "
        "Compensated FIFO on the next incoming move for the same "
        "(product, location) pair.",
    )
    fifo_neg_origin_value = fields.Monetary(
        string="Negative Stock Initial Value",
        currency_field="company_currency_id",
        copy=False,
        readonly=True,
    )
    fifo_neg_compensation_move_ids = fields.One2many(
        "account.move",
        "fifo_neg_origin_move_id",
        string="Negative Stock Compensation Entries",
        readonly=True,
    )

    def _compute_remaining_qty(self):
        res = super()._compute_remaining_qty()
        ro_fifo_moves = self.filtered(
            lambda move: (
                move.company_id.fifo_per_location
                and move.product_id.cost_method == "fifo"
                and not move.product_id.lot_valuated
            )
        )
        if not ro_fifo_moves:
            return res
        # Share a request-scoped cache across the batch (e.g. list view
        # showing N moves of the same product/location). Reduces one
        # _get_fifo_stack call per (product, location) pair instead of
        # one per move. Without this, a 80-row view takes ~4s; with it,
        # under 0.5s for typical groupings.
        cache = self.env.context.get("fifo_stack_cache")
        if cache is None:
            cache = {}
            ro_fifo_moves = ro_fifo_moves.with_context(fifo_stack_cache=cache)
        # Prefetch the location-related fields used inside the loop in one
        # round-trip; avoids one DB hit per move.
        ro_fifo_moves.fetch(["location_dest_id", "product_id"])
        for move in ro_fifo_moves:
            move.remaining_qty = 0
            if move.location_dest_id._should_be_valued():
                location = move.location_dest_id
                remaining_by_product = move.product_id.with_company(
                    move.company_id
                )._get_remaining_moves_ro(location=location)
                move.remaining_qty = remaining_by_product.get(move.product_id, {}).get(
                    move, 0
                )
        return res

    def search_remaining_qty(self, operator, value):
        """For companies with ``fifo_per_location``, iterate per location so
        the search result matches the per-location ``remaining_qty`` computed
        by ``_compute_remaining_qty``. Falls back to the base behavior for
        companies that use company-wide FIFO."""
        if operator != "=" or not isinstance(value, bool) or value is not True:
            return super().search_remaining_qty(operator, value)
        ro_companies = self.env.companies.filtered("fifo_per_location")
        if not ro_companies:
            return super().search_remaining_qty(operator, value)
        # Non-RO companies: keep base behavior on those
        other_companies = self.env.companies - ro_companies
        move_ids = []
        if other_companies:
            base_domain = super(
                StockMove, self.with_context(allowed_company_ids=other_companies.ids)
            ).search_remaining_qty(operator, value)
            # base returns [('id', 'in', ids)]
            if base_domain and isinstance(base_domain[0], tuple):
                move_ids += list(base_domain[0][2])

        # RO companies: iterate locations × products
        products = (
            "default_product_id" in self.env.context
            and self.env["product.product"].browse(
                self.env.context["default_product_id"]
            )
            or self.env["product.product"]
        )
        for company in ro_companies:
            company_products = products
            if not company_products:
                company_products = self.env["product.product"].search(
                    [("is_storable", "=", True), ("qty_available", ">", 0)]
                )
            locations = self.env["stock.location"].search(
                [
                    ("is_valued", "=", True),
                    ("company_id", "=", company.id),
                ]
            )
            for location in locations:
                remaining = company_products.with_company(
                    company
                )._get_remaining_moves_ro(location=location)
                for qty_by_move in remaining.values():
                    move_ids.extend(m.id for m in qty_by_move)
        return [("id", "in", list(set(move_ids)))]

    @api.depends("value", "quantity", "product_id.stock_move_ids.value")
    def _compute_remaining_value(self):
        # ``remaining_qty`` is expressed in the product's reference UoM while
        # ``move.quantity`` is expressed in the move's own UoM, so the ratio
        # core computes is off by the conversion factor whenever the two
        # differ (product in m, reception encoded in mm). Recompute it here
        # against the valued quantity, which is always in the product UoM.
        ro_fifo_moves = self.filtered(
            lambda move: (
                move.company_id.fifo_per_location
                and move.product_id.cost_method == "fifo"
                and not move.product_id.lot_valuated
                and move.uom_id != move.product_id.uom_id
            )
        )
        res = super(StockMove, self - ro_fifo_moves)._compute_remaining_value()
        for move in ro_fifo_moves:
            if not move.is_in:
                move.remaining_value = 0
                continue
            valued_qty = move._get_valued_qty()
            ratio = move.remaining_qty / valued_qty if valued_qty else 0
            move.remaining_value = ratio * move.value if ratio else 0
        return res

    def _action_done(self, cancel_backorder=False):
        ro_fifo_moves_out = self.filtered(
            lambda m: (
                m._is_out()
                and m.product_id.cost_method == "fifo"
                and m.company_id.fifo_per_location
                and not m.product_id.lot_valuated
                and m.uom_id.compare(m.quantity, 0) != 0
            )
        )
        res = super(StockMove, self - ro_fifo_moves_out)._action_done(
            cancel_backorder=cancel_backorder
        )
        if ro_fifo_moves_out:
            moves_out_fifo_splitted = ro_fifo_moves_out._split_for_fifo_assignment()
            for move in moves_out_fifo_splitted:
                # a split move that took the picked lines over already ships
                # them: setting the quantity again would put it all on the
                # first line and lose the lots of the others
                lines_qty = sum(move.move_line_ids.mapped("quantity_product_uom"))
                if move.product_id.uom_id.compare(lines_qty, move.product_qty):
                    move._set_quantity_done(move.quantity)
                move.picked = True
            # These moves now carry the value of their FIFO slice, zero
            # included: ``_set_value`` must keep it, not walk the stack again.
            res += super(
                StockMove,
                (ro_fifo_moves_out + moves_out_fifo_splitted).with_context(
                    l10n_ro_fifo_split_valued=True
                ),
            )._action_done(cancel_backorder=cancel_backorder)
        return res

    def _set_value(self, recompute_date=None, skip_check=False):
        """Value the Romanian per-location FIFO out moves from their own layers.

        Odoo 20 replaced the ``correction_quantity`` argument -- the quantity
        delta of an edit made after validation -- with ``recompute_date``, the
        point from which core replays the whole valuation timeline. There is no
        delta to scale by any more, so a corrected move is valued again at the
        unit cost it was given at validation: the FIFO layers it consumed were
        used up then and cannot be walked a second time, which is why 19.0
        scaled the value it already carried rather than re-reading the stack.
        """
        ro_fifo_out_moves = self.filtered(
            lambda move: (
                move.company_id.fifo_per_location
                and move._is_out()
                and move.product_id.cost_method == "fifo"
                and not move.product_id.lot_valuated
            )
        )
        res = super(StockMove, self - ro_fifo_out_moves)._set_value(
            recompute_date=recompute_date, skip_check=skip_check
        )
        if ro_fifo_out_moves:
            for move in ro_fifo_out_moves:
                if recompute_date:
                    # A quantity edited after the move was done. ``price_unit``
                    # is the FIFO unit cost the split wrote at validation, so
                    # the corrected quantity is valued at the same cost.
                    if move.price_unit:
                        move.value = -(move.price_unit * move._get_valued_qty())
                    continue
                if move.value_manual or self.env.context.get(
                    "l10n_ro_fifo_split_valued"
                ):
                    # The split carries the FIFO slice as a magnitude; these
                    # are all outgoing moves, which Odoo 20 stores negative.
                    move.value = -move.value_manual
                    continue
                value = 0
                for move_line in move.move_line_ids:
                    value += move.product_id.with_company(
                        move.company_id
                    )._run_fifo_value(
                        move_line.quantity_product_uom,
                        lot=move_line.lot_id,
                        at_date=move.date,
                        location=move_line.location_id,
                    )
                # Odoo 20 stores the value of an outgoing move negative, the
                # way core does two lines up in its own FIFO branch.
                move.value = -value
        # AVG: mark outgoing moves that consumed more than the on-hand qty
        # at the source location, so they get compensated on the next IN.
        # For FIFO this is handled by the explicit split into FIFO layers.
        avg_out_moves = self.filtered(
            lambda m: (
                m.company_id.fifo_per_location
                and m.company_id.fifo_location_negative_compensation
                and m._is_out()
                and m.product_id.cost_method == "average"
                and not m.product_id.lot_valuated
                and not m.fifo_neg_pending_qty
            )
        )
        for move in avg_out_moves:
            product_at_loc = move.product_id.with_company(move.company_id).with_context(
                location=move.location_id.id
            )
            qty_avail_before = product_at_loc.qty_available
            valued_qty = move._get_valued_qty()
            if not valued_qty:
                continue
            # Deficit = how much of this OUT exceeded the on-hand stock at the
            # source. Odoo 20 values the move once it is done, so what is on
            # hand already counts this move out and its quantity is added back
            # to read the position it left from. Without that the whole
            # quantity looked like a deficit, and the next incoming move
            # re-priced units that were never short.
            if move.state == "done":
                qty_avail_before += valued_qty
            deficit = valued_qty - max(0, qty_avail_before)
            if move.product_id.uom_id.compare(deficit, 0) <= 0:
                continue
            unit_price = -move.value / valued_qty if valued_qty else 0
            move.write(
                {
                    "fifo_neg_pending_qty": deficit,
                    "fifo_neg_origin_value": unit_price * deficit,
                }
            )
        # Negative stock compensation on incoming moves (FIFO and AVG).
        ins = self.filtered(
            lambda m: (
                m.company_id.fifo_per_location
                and m.company_id.fifo_location_negative_compensation
                and m.is_in
                and m.product_id.cost_method in ("fifo", "average")
                and not m.product_id.lot_valuated
            )
        )
        for move in ins:
            move._fifo_neg_apply_compensation()
        return res

    def _get_value_from_origin_move(
        self,
        quantity,
        forced_std_price=False,
        ignore_manual_update=False,
    ):
        origins = self.move_orig_ids
        if origins:
            # A move can have several origins: the FIFO split cuts the outgoing
            # leg of a two-step transfer into one move per stock layer, and all
            # of them feed the receipt at the destination. The value is the
            # share of all of them, not of the first one only.
            origin_qty = origin_value = 0.0
            for move_origin in origins:
                origin_data = move_origin._get_value_data(
                    forced_std_price=forced_std_price,
                    ignore_manual_update=ignore_manual_update,
                )
                origin_qty += origin_data["quantity"]
                origin_value += origin_data["value"]
            proportion = quantity / origin_qty if origin_qty else 0
            value = proportion * origin_value
            return {
                "value": value,
                "quantity": quantity,
                "description": self.env._(
                    "Value based on origin move %(reference)s",
                    reference=", ".join(origins.mapped("reference")),
                ),
            }
        return {}

    def _get_value_from_std_price(self, quantity, std_price=False):
        res = super()._get_value_from_std_price(quantity=quantity, std_price=std_price)
        ro_fifo_move_with_origin = self.filtered(
            lambda move: (
                move.company_id.fifo_per_location
                and move.product_id.cost_method == "fifo"
                and not move.product_id.lot_valuated
                and move.move_orig_ids
                and quantity
            )
        )

        if ro_fifo_move_with_origin:
            res = ro_fifo_move_with_origin._get_value_from_origin_move(
                quantity=quantity
            )
        return res

    def _split_for_fifo_assignment(self):
        """Splits moves based on FIFO list coming from product
        _run_fifo_layers."""
        # The FIFO stack must be walked for what this move is actually
        # shipping right now - `move.quantity` (what's picked, the same
        # quantity core's own `_create_backorder` compares against
        # `product_uom_qty` to decide what goes to a backorder) - not for
        # `product_uom_qty`/`product_qty`, the *ordered* demand. When an
        # operator ships less than ordered (reducing `quantity` so the rest
        # backorders, the normal Odoo workflow), `product_uom_qty` stays at
        # the full order on purpose. Consuming/valuing against it here
        # would draw FIFO layers - and split off an extra stock.move - for
        # the un-shipped remainder too, shipping the full original demand
        # regardless of what was actually picked.
        self.invalidate_recordset(["product_uom_qty", "quantity", "product_qty"])
        fifo_split_vals_list = []
        for move in self:
            # Everything below - the FIFO layers, `quantity`, the consistency
            # check - is expressed in the product's reference UoM, the unit
            # the FIFO stack and `_split` work in. `move.quantity` is in the
            # move's own UoM, so it is converted on every crossing between
            # the two.
            uom = move.product_id.uom_id
            quantity_to_ship = move.uom_id._compute_quantity(
                move.quantity, uom, round=False
            )
            fifo_list = (
                move.product_id.with_company(move.company_id)
                .with_context(location=move.location_id.ids)
                ._run_fifo_layers(quantity_to_ship, location=move.location_id)
            )
            quantity = quantity_to_ship
            vals_before = len(fifo_split_vals_list)
            while uom.compare(quantity, 0) > 0 and fifo_list:
                fifo_split_vals_list, quantity = self._l10n_ro_process_fifo_split(
                    move, fifo_list, quantity, fifo_split_vals_list
                )
            # Safety net: whatever's left on `move` plus whatever got split
            # off of it must add up to what this move is actually shipping
            # (`quantity_to_ship`), not more, not less. If it doesn't, stop
            # instead of silently shipping/valuing the wrong amount -
            # nothing has been marked done yet at this point.
            split_qty_for_move = 0.0
            for vals in fifo_split_vals_list[vals_before:]:
                # `_split` keeps the move's UoM when the quantity survives the
                # round-trip and falls back to the product UoM otherwise, so
                # read the UoM off the values instead of assuming one.
                vals_uom = (
                    self.env["uom.uom"].browse(vals["uom_id"])
                    if vals.get("uom_id")
                    else move.uom_id
                )
                split_qty_for_move += vals_uom._compute_quantity(
                    vals.get("quantity", 0.0), uom, round=False
                )
            accounted_for = (
                move.uom_id._compute_quantity(move.quantity, uom, round=False)
                + split_qty_for_move
            )
            if uom.compare(accounted_for, quantity_to_ship):
                raise UserError(
                    self.env._(
                        "Verificare de consistență FIFO eșuată la transferul"
                        " %(picking)s, produsul %(product)s: se livrează"
                        " %(shipping)s dar %(accounted)s a fost procesat la"
                        " validare. Nimic nu a fost livrat încă - anulează și"
                        " reia operația (verifică rezervarea/cantitatea).",
                        picking=move.picking_id.display_name,
                        product=move.product_id.display_name,
                        shipping=quantity_to_ship,
                        accounted=accounted_for,
                    )
                )
        if fifo_split_vals_list:
            # ``value_manual`` creates a ``product.value`` (Inventory/
            # Administrator only); here it is computed from the FIFO stack,
            # not typed by the user, so a warehouse user may validate.
            fifo_splitted_moves = (
                self.env["stock.move"]
                .with_context(l10n_ro_fifo_value=True)
                .create(fifo_split_vals_list)
            )
            fifo_splitted_moves.write({"state": "assigned"})
            return fifo_splitted_moves
        return self.env["stock.move"]

    @api.model
    def _l10n_ro_update_fifo_move(self, fifo_item, move):
        """Updates the move based on FIFO item."""
        if move:
            move._set_quantity_done(move.quantity)

    @api.model
    def _l10n_ro_process_fifo_split(
        self, move, fifo_list, quantity, fifo_split_vals_list
    ):
        """Processes the FIFO split for a given move.

        ``quantity`` and the quantities carried by ``fifo_list`` are in the
        product's reference UoM - the unit the FIFO stack, ``_split`` and
        ``price_unit`` all work in. ``move.quantity`` is in the move's own
        UoM, so it is converted whenever the two meet."""
        uom = move.product_id.uom_id
        fifo_item = fifo_list.pop(0)
        fifo_quantity = fifo_item["quantity"]
        # A slice with nothing left to consume (a stack move with zero valued
        # quantity, or a rounding residue) carries no value and cannot become
        # a stock move: ``_split`` returns no values for a quantity that is
        # zero at the UoM rounding. Drop it and keep consuming the next one.
        if uom.compare(fifo_quantity, 0) <= 0:
            return fifo_split_vals_list, quantity
        # ``price_unit`` on a stock move is per product UoM (core multiplies
        # it by ``product_qty``), so it needs no conversion.
        unit_value = fifo_item["value"] / fifo_quantity
        if uom.compare(fifo_quantity, quantity) < 0:
            new_move_vals_list = move.with_context(l10n_ro_fifo_split=True)._split(
                fifo_quantity
            )
            if not new_move_vals_list:
                # A move that cannot be split here would keep the whole quantity
                # without any FIFO value: no ``value_manual``, no ``price_unit``
                # and no tracking, and ``_set_value`` would then value it out of
                # the stack. A flow that refuses the split (repair does it for
                # its own moves) has to allow it for ``l10n_ro_fifo_split``.
                raise UserError(
                    self.env._(
                        "The move %(move)s for %(product)s cannot be split per"
                        " FIFO layer, so it cannot be valued.",
                        move=move.reference or move.display_name,
                        product=move.product_id.display_name,
                    )
                )
            new_move_vals_list[0].update(
                {
                    "value_manual": fifo_item["value"],
                    "price_unit": unit_value,
                }
            )
            quantity -= fifo_quantity
            move_lines = move._l10n_ro_detach_move_lines(fifo_quantity)
            if move_lines:
                new_move_vals_list[0]["move_line_ids"] = [Command.set(move_lines.ids)]
            else:
                move.quantity = uom._compute_quantity(
                    quantity, move.uom_id, round=False
                )
        else:
            quantity = 0
            # What is left on the move after the previous slices were split
            # off, back in the product UoM.
            move_qty = move.uom_id._compute_quantity(move.quantity, uom, round=False)
            move_vals = {
                "value_manual": unit_value * move_qty,
                "price_unit": unit_value,
            }
            # No-split case: the whole move is on negative stock (forced value).
            # Mark it for compensation on the next incoming move.
            if (
                not fifo_item.get("move_id")
                and move.company_id.fifo_location_negative_compensation
            ):
                # ``fifo_neg_pending_qty`` is consumed against
                # ``_get_valued_qty()`` in ``_fifo_neg_apply_compensation``,
                # so it is stored in the product UoM too.
                move_vals["fifo_neg_pending_qty"] = move_qty
                move_vals["fifo_neg_origin_value"] = unit_value * move_qty
            move.with_context(l10n_ro_fifo_value=True).write(move_vals)
            new_move_vals_list = []
            if fifo_item:
                move._l10n_ro_update_fifo_move(fifo_item, move)
        if new_move_vals_list:
            for new_move_vals in new_move_vals_list:
                self._l10n_ro_update_fifo_split_move_vals(
                    move, new_move_vals, fifo_item, fifo_quantity
                )
        fifo_split_vals_list += new_move_vals_list
        return fifo_split_vals_list, quantity

    def _l10n_ro_detach_move_lines(self, quantity):
        """Take ``quantity`` (product UoM) of the move lines off this move.

        The lines leave the move as they are - with the lot, package and
        owner the operator picked - so the move split off for a FIFO layer
        ships those, instead of reserving its quantity again from the quants
        by the removal strategy, which ships whatever lot comes first. The
        last lines go first; a line larger than what is left is cut in two.
        Returns the detached lines, to be linked to the split move.
        """
        self.ensure_one()
        uom = self.product_id.uom_id
        detached = self.env["stock.move.line"]
        lines = self.move_line_ids.filtered(lambda ml: ml.quantity)
        if not lines:
            return detached
        for line in reversed(lines):
            if uom.compare(quantity, 0) <= 0:
                break
            line_qty = line.quantity_product_uom
            if uom.compare(line_qty, quantity) <= 0:
                detached |= line
                quantity -= line_qty
                continue
            take = uom._compute_quantity(quantity, line.uom_id, round=False)
            detached |= line.copy({"quantity": take, "picked": line.picked})
            line.quantity -= take
            quantity = 0
        detached.write({"move_id": False})
        return detached

    @api.model
    def _l10n_ro_update_fifo_split_move_vals(
        self, move, new_move_vals, fifo_item, fifo_quantity
    ):
        """Updates the move vals for a FIFO split move."""
        new_move_vals["picking_id"] = move.picking_id.id
        # ``fifo_quantity`` is in the product UoM, ``quantity`` is stored in
        # the new move's own UoM. ``_split`` keeps the original move's UoM
        # when the quantity survives the conversion round-trip and falls back
        # to the product UoM otherwise, so read the target unit off the values
        # instead of assuming one, and convert the way ``_split`` does.
        vals_uom = (
            self.env["uom.uom"].browse(new_move_vals["uom_id"])
            if new_move_vals.get("uom_id")
            else move.uom_id
        )
        new_move_vals["quantity"] = move.product_id.uom_id._compute_quantity(
            fifo_quantity, vals_uom, rounding_method="HALF-UP"
        )
        new_move_vals["date"] = move.date
        # Mark split moves generated from a 'forced value' (negative stock on
        # the location) so they get compensated on the next incoming move.
        if (
            not fifo_item.get("move_id")
            and move.company_id.fifo_location_negative_compensation
        ):
            new_move_vals["fifo_neg_pending_qty"] = fifo_quantity
            new_move_vals["fifo_neg_origin_value"] = fifo_item["value"]

    # ------------------------------------------------------------------
    # Negative stock compensation
    # ------------------------------------------------------------------
    def _fifo_neg_apply_compensation(self):
        """Allocate the current incoming move's value over previous outgoing
        moves with ``fifo_neg_pending_qty > 0`` on the same
        (product, location_dest_id) pair and emit a correction accounting
        entry for the price difference.

        Idempotent: if this incoming move has already generated compensation
        entries (e.g. _set_value is re-called when the invoice is posted),
        we return immediately to avoid doubling the effect."""
        self.ensure_one()
        if self.sudo().fifo_neg_compensation_move_ids:
            return
        location = self.location_dest_id
        if not location._should_be_valued():
            return
        valued_qty = self._get_valued_qty()
        if not valued_qty or not self.value:
            return
        pending_moves = self.env["stock.move"].search(
            [
                ("product_id", "=", self.product_id.id),
                ("location_id", "=", location.id),
                ("company_id", "=", self.company_id.id),
                ("fifo_neg_pending_qty", ">", 0),
                ("state", "=", "done"),
                ("date", "<=", self.date),
            ],
            order="date, id",
        )
        if not pending_moves:
            return
        in_price = self.value / valued_qty
        remaining_in_qty = valued_qty
        line_vals = []
        for out_move in pending_moves:
            if remaining_in_qty <= 0:
                break
            consume_qty = min(out_move.fifo_neg_pending_qty, remaining_in_qty)
            if not consume_qty:
                continue
            unit_origin = (
                out_move.fifo_neg_origin_value / out_move.fifo_neg_pending_qty
                if out_move.fifo_neg_pending_qty
                else 0
            )
            old_value_for_qty = unit_origin * consume_qty
            new_value_for_qty = in_price * consume_qty
            delta = new_value_for_qty - old_value_for_qty
            out_move.write(
                {
                    # The out move carries its value negative, so raising what
                    # it is worth by ``delta`` subtracts here.
                    "value": out_move.value - delta,
                    "fifo_neg_pending_qty": out_move.fifo_neg_pending_qty - consume_qty,
                    "fifo_neg_origin_value": out_move.fifo_neg_origin_value
                    - old_value_for_qty,
                }
            )
            remaining_in_qty -= consume_qty
            if self.company_id.currency_id.is_zero(delta):
                continue
            line_vals += self._fifo_neg_build_adjust_lines(out_move, delta)
        if not line_vals:
            return
        journal = self.company_id.account_stock_journal_id
        if not journal:
            _logger.warning(
                "FIFO compensation: missing stock journal on company %s",
                self.company_id.display_name,
            )
            return
        adjust = (
            self.env["account.move"]
            .sudo()
            .create(
                {
                    "ref": self.env._(
                        "Negative stock compensation %s",
                        self.reference or self.name,
                    ),
                    "journal_id": journal.id,
                    "date": self.env.context.get("force_period_date")
                    or fields.Date.context_today(self),
                    "fifo_neg_origin_move_id": self.id,
                    "line_ids": [Command.create(v) for v in line_vals],
                }
            )
        )
        adjust._post()
        return adjust

    def _fifo_neg_build_adjust_lines(self, out_move, delta):
        """Journal lines for the negative stock correction of ``out_move``.

        The correction is a top-up of the move's own entry, so it posts on the
        same accounts, picked by its Romanian move type: expense / stock for a
        delivery, the two stock accounts for an internal transfer, and so on.
        An overvalued move (``delta < 0``) is corrected in red (storno)."""
        lines = out_move._get_l10n_ro_move_line_vals_list(
            out_move._get_l10n_ro_move_type_account_list(), [], forced_value=delta
        )
        label = self.env._(
            "FIFO location compensation: %(product)s / %(loc)s",
            product=out_move.product_id.display_name,
            loc=out_move.location_id.display_name,
        )
        for line in lines:
            line["name"] = label
        return lines
