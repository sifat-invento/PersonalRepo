from odoo import fields, models


class IslSaleRejectWizard(models.TransientModel):
    _name = 'isl.sale.reject.wizard'
    _description = "Reject Sales Order"

    order_id = fields.Many2one('sale.order', required=True, ondelete='cascade')
    note = fields.Text(string="Rejection Note", required=True)

    def action_reject(self):
        self.order_id._isl_reject(self.note)
        return {'type': 'ir.actions.act_window_close'}
