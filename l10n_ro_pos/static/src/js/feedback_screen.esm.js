import {FeedbackScreen} from "@point_of_sale/app/screens/feedback_screen/feedback_screen";
import {PartnerList} from "@point_of_sale/app/screens/partner_list/partner_list";
import {_t} from "@web/core/l10n/translation";
import {makeAwaitable} from "@point_of_sale/app/utils/make_awaitable_dialog";
import {patch} from "@web/core/utils/patch";

patch(FeedbackScreen.prototype, {
    /**
     * A fiscal receipt settles the sale on its own, so the POS does not
     * invoice by default. The customer who needs an invoice asks for one at
     * the counter, usually after paying -- which is the only moment this
     * button has to cover. The customer is often picked only then, so the
     * button does not wait for one: it asks.
     */
    get canGenerateInvoice() {
        const order = this.currentOrder;
        return Boolean(
            order &&
            order.isSynced &&
            !order.is_singly_invoiced &&
            !order.account_move &&
            !order.isRefund
        );
    },

    async generateInvoice() {
        this.stopAutomaticSkip();
        const order = this.currentOrder;
        if (!order || !order.isSynced || this.l10nRoInvoicing) {
            return;
        }
        this.l10nRoInvoicing = true;
        try {
            // The order is paid and synced: the customer is written on the
            // server, where the invoice is made, and only then on the till.
            let partner = order.getPartner();
            if (!partner) {
                partner = await makeAwaitable(this.dialog, PartnerList);
                if (!partner) {
                    return;
                }
                await this.pos.data.ormWrite("pos.order", [order.id], {
                    partner_id: partner.id,
                });
            }
            await this.pos.data.call("pos.order", "action_pos_order_invoice", [
                [order.id],
            ]);
            // Re-read the order: the invoice is what we are about to hand over.
            await this.pos.data.loadServerOrders([["id", "=", order.id]]);
            const downloadAction = await this.pos.data.call(
                "pos.order",
                "action_invoice_download_pdf",
                [order.id]
            );
            await this.pos.action.doAction(downloadAction);
            this.pos.notification.add(_t("Invoice generated successfully."), {
                type: "success",
            });
        } catch (error) {
            this.pos.notification.add(
                error.data?.message || error.message || _t("Error generating invoice"),
                {type: "danger"}
            );
        } finally {
            this.l10nRoInvoicing = false;
        }
    },
});
