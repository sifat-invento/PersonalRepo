from odoo import fields, models


class ApprovalHistoryMixin(models.AbstractModel):
    """Optional: inherit it to show the approval history as a tab / smart button
    on a form, e.g. ``<field name="approval_history_ids"/>``. Tracking itself works
    on any model without this mixin."""
    _name = 'approval.history.mixin'
    _description = 'Approval History Mixin'

    approval_history_ids = fields.One2many('approval.history', 'res_id',
                                           string='Approval History', readonly=True)
    approval_history_count = fields.Integer(compute='_compute_approval_history_count')

    def _compute_approval_history_count(self):
        counts = dict(self.env['approval.history']._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)],
            ['res_id'], ['__count']))
        for record in self:
            record.approval_history_count = counts.get(record.id, 0)

    def action_view_approval_history(self):
        return self.env['approval.history'].action_open_for_records(self._name, self.ids)
