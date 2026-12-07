from odoo import fields, models


class DynamicApprovalRejectWizard(models.TransientModel):
    _name = 'dynamic.approval.reject.wizard'
    _description = 'Reject Approval Request'

    request_ids = fields.Many2many('dynamic.approval.request', required=True)
    reason = fields.Text(required=True)

    def action_reject(self):
        self.request_ids.action_reject(self.reason)
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
