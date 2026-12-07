from odoo import fields, models
from odoo.exceptions import UserError


class IslDeliveryCancelWizard(models.TransientModel):
    """Cancel a delivery that came back from a trip (Not Delivered / partial remainder): the delivery
    order is cancelled and its goods go back Output -> Stock (return of the Pick)."""
    _name = 'isl.delivery.cancel.wizard'
    _description = "Cancel Delivery and Return to Stock"

    picking_id = fields.Many2one('stock.picking', string="Delivery", required=True, readonly=True)
    partner_id = fields.Many2one(related='picking_id.partner_id')
    reason = fields.Char(string="Cancellation Reason", required=True)

    def action_confirm(self):
        self.ensure_one()
        if not (self.reason or '').strip():
            raise UserError(self.env._("Enter the cancellation reason."))
        self.picking_id._isl_cancel_and_return_to_stock(self.reason)
        return True
