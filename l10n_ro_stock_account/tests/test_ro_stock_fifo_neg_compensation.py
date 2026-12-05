# Copyright (C) 2026 NextERP Romania SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).


class FifoNegCompensationCases:
    """The negative stock compensation posts on the accounts of the move it
    corrects, not always on the expense account (#1764)."""

    def _receive_at(self, location, qty, price):
        self.run_test_case(
            {
                "steps": [
                    {
                        "type": "purchase",
                        "currency_id": self.env.company.currency_id,
                        "partner_id": self.supplier_1,
                        "product_id": self.product_fifo,
                        "location": location,
                        "step": 1,
                        "qty": qty,
                        "stock_qty": qty,
                        "inv_qty": qty,
                        "price": price,
                        "inv_price": price,
                    }
                ]
            }
        )

    def _move_out_of_empty(self, location_dest, qty):
        move = self.env["stock.move"].create(
            {
                "product_id": self.product_fifo.id,
                "product_uom_qty": qty,
                "product_uom": self.product_fifo.uom_id.id,
                "location_id": self.location1.id,
                "location_dest_id": location_dest.id,
                "company_id": self.env.company.id,
            }
        )
        move._action_confirm()
        move._set_quantity_done(qty)
        move.picked = True
        move._action_done()
        return move

    def _compensation_balances(self, move):
        entries = self.env["account.move"].search(
            [("fifo_neg_origin_move_id", "!=", False)]
        )
        self.assertEqual(len(entries), 1, "One compensation entry")
        balances = {}
        for line in entries.line_ids:
            code = line.account_id.code
            balances[code] = balances.get(code, 0.0) + line.balance
        return {code: bal for code, bal in balances.items() if bal}

    def test_fifo_neg_compensation_internal_transfer(self):
        """4 units leave an empty warehouse at 80 for another warehouse, then
        arrive at 100: the 80 difference goes between the two stock accounts,
        like the transfer's own entry."""
        self.env.company.fifo_location_negative_compensation = True
        self.product_fifo.standard_price = 80
        move = self._move_out_of_empty(self.location, 4)
        self.assertAlmostEqual(abs(move.value), 320.0)
        self._receive_at(self.location1, 4, 100)
        balances = self._compensation_balances(move)
        self.assertEqual(
            balances,
            {"371000": 80.0, "371001": -80.0},
            "Dr stock of the destination / Cr stock of the source, nothing on 607",
        )

    def test_fifo_neg_compensation_delivery(self):
        """A delivery out of an empty warehouse is corrected on the delivery's
        own accounts: expense of the location / stock."""
        self.env.company.fifo_location_negative_compensation = True
        self.product_fifo.standard_price = 80
        move = self._move_out_of_empty(
            self.env.ref("stock.stock_location_customers"), 4
        )
        self._receive_at(self.location1, 4, 100)
        balances = self._compensation_balances(move)
        self.assertEqual(balances, {"607001": 80.0, "371001": -80.0})
