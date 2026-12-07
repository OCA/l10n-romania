# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import api, models


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._l10n_ro_take_refunded_lots()
        return lines

    def _l10n_ro_delivered_lot_names(self):
        """Lots that actually left the shelf for this receipt line.

        The receipt keeps the lot typed at the till, but the delivery may
        have been put right afterwards (a lot that was not on the shelf):
        the goods come back with the lot they really left with.
        """
        self.ensure_one()
        move_lines = self.order_id.picking_ids.move_line_ids.filtered(
            lambda ml: ml.product_id == self.product_id
            and ml.state == "done"
            and ml.lot_id
            and ml.location_dest_id.usage == "customer"
        )
        names = []
        for name in move_lines.lot_id.mapped("name"):
            if name not in names:
                names.append(name)
        return names

    def _l10n_ro_take_refunded_lots(self):
        """A return takes back the lots of the receipt it refunds.

        The goods are valued FIFO per lot: a return that comes back with no
        lot, or with a lot that never left the shelf, cannot be put back (the
        delivery refuses it) or is put back on the wrong cost. The lots that
        were really delivered for the refunded line win; the lots typed on
        the receipt are the fallback. The lots not returned yet come first,
        as many as the quantity returned.
        """
        for line in self:
            refunded = line.refunded_orderline_id
            if not refunded or line.product_id.tracking not in ("lot", "serial"):
                continue
            delivered = refunded._l10n_ro_delivered_lot_names()
            typed = line.pack_lot_ids.mapped("lot_name")
            if typed and (not delivered or set(typed) <= set(delivered)):
                continue
            names = delivered or refunded.pack_lot_ids.mapped("lot_name")
            if not names:
                continue
            returned = (refunded.refund_orderline_ids - line).pack_lot_ids.mapped(
                "lot_name"
            )
            left = [name for name in names if name not in returned] or names
            if line.product_id.tracking == "serial":
                left = left[: int(abs(line.qty))]
            else:
                left = left[:1]
            line.pack_lot_ids.unlink()
            self.env["pos.pack.operation.lot"].create(
                [{"pos_order_line_id": line.id, "lot_name": name} for name in left]
            )
