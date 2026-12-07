from odoo import api, fields, models
from odoo.exceptions import ValidationError


class DynamicApprovalDelegation(models.Model):
    _name = 'dynamic.approval.delegation'
    _description = 'Dynamic Approval Delegation'
    _order = 'date_from desc, id desc'

    user_id = fields.Many2one('res.users', string='Absent Approver', required=True,
                              domain=[('share', '=', False)], index=True)
    delegate_id = fields.Many2one('res.users', string='Approves Instead', required=True,
                                  domain=[('share', '=', False)])
    date_from = fields.Date(string='From', required=True, default=fields.Date.context_today)
    date_to = fields.Date(string='To', required=True)
    rule_ids = fields.Many2many(
        'dynamic.approval.rule', string='Rules',
        help='Leave empty to delegate every rule of the absent approver.')
    amount_from = fields.Float(string='Amount From',
                               help='Only documents of at least this amount.')
    amount_to = fields.Float(string='Amount To',
                             help='Only documents up to this amount. 0: no upper limit.')
    note = fields.Char()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('user_id', 'delegate_id')
    def _compute_display_name(self):
        for delegation in self:
            delegation.display_name = self.env._(
                '%(user)s → %(delegate)s', user=delegation.user_id.name or '',
                delegate=delegation.delegate_id.name or '')

    @api.constrains('user_id', 'delegate_id', 'date_from', 'date_to', 'amount_from',
                    'amount_to')
    def _check_delegation(self):
        for delegation in self:
            if delegation.user_id == delegation.delegate_id:
                raise ValidationError(self.env._('An approver cannot delegate to themselves.'))
            if delegation.date_to < delegation.date_from:
                raise ValidationError(self.env._('The end date is before the start date.'))
            if delegation.amount_to and delegation.amount_to < delegation.amount_from:
                raise ValidationError(self.env._(
                    '"Amount To" must be greater than "Amount From".'))

    @api.model
    def _get_delegates(self, approvers, rule, amount, day=None):
        """Users approving instead of ``approvers`` absent on ``day`` (today) for a
        document of ``amount`` under ``rule``."""
        if not approvers:
            return self.env['res.users']
        day = day or fields.Date.context_today(self)
        delegations = self.sudo().search([
            ('user_id', 'in', approvers.ids),
            ('date_from', '<=', day), ('date_to', '>=', day),
            ('amount_from', '<=', amount),
            ('company_id', 'in', [rule.company_id.id or self.env.company.id, False]),
        ])
        delegations = delegations.filtered(
            lambda d: (not d.amount_to or amount <= d.amount_to)
            and (not d.rule_ids or rule in d.rule_ids))
        return delegations.delegate_id.filtered(lambda u: u.active and not u.share)
