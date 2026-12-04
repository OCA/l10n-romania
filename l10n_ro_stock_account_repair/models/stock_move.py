# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import api, models

from odoo.addons.repair.models.stock_move import StockMove as RepairStockMove


class StockMove(models.Model):
    _inherit = "stock.move"

    def _split(self, qty, restrict_partner_id=False):
        """Let a repair part be split per FIFO layer.

        ``repair`` never splits its own moves, so that a repair ended with
        partially consumed parts does not leave backorders behind. The per
        location FIFO of ``l10n_ro_stock_account`` splits an outgoing move into
        one move per consumed layer, each one valued at that layer: that split
        is asked with ``l10n_ro_fifo_split`` in the context and goes on past
        the repair refusal. Any other split of a repair move is still refused.
        """
        if self.repair_id and self.env.context.get("l10n_ro_fifo_split"):
            return super(RepairStockMove, self)._split(
                qty, restrict_partner_id=restrict_partner_id
            )
        return super()._split(qty, restrict_partner_id=restrict_partner_id)

    @api.model
    def _l10n_ro_update_fifo_split_move_vals(
        self, move, new_move_vals, fifo_item, fifo_quantity
    ):
        """Keep the layer moves split off a repair part on that repair."""
        res = super()._l10n_ro_update_fifo_split_move_vals(
            move, new_move_vals, fifo_item, fifo_quantity
        )
        if move.repair_id:
            new_move_vals["repair_id"] = move.repair_id.id
            new_move_vals["repair_line_type"] = move.repair_line_type
        return res
