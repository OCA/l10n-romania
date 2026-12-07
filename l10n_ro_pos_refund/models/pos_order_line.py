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

    def _l10n_ro_take_refunded_lots(self):
        """A return takes back the lots of the receipt it refunds.

        The goods are valued FIFO per lot: a return that comes back with no
        lot cannot be put back on the shelf (the delivery refuses it) or is
        put back on the wrong cost. The till copies the lots when the
        return is made from the receipt; when it did not (offline, an older
        screen), they are taken here from the refunded line, the lots not
        returned yet first, as many as the quantity returned.
        """
        for line in self:
            refunded = line.refunded_orderline_id
            if (
                not refunded
                or line.pack_lot_ids
                or not refunded.pack_lot_ids
                or line.product_id.tracking not in ("lot", "serial")
            ):
                continue
            returned = (refunded.refund_orderline_ids - line).pack_lot_ids.mapped(
                "lot_name"
            )
            names = refunded.pack_lot_ids.mapped("lot_name")
            left = [name for name in names if name not in returned] or names
            if line.product_id.tracking == "serial":
                left = left[: int(abs(line.qty))]
            else:
                left = left[:1]
            self.env["pos.pack.operation.lot"].create(
                [{"pos_order_line_id": line.id, "lot_name": name} for name in left]
            )
