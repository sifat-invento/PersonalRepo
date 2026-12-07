from odoo import api, fields, models
from odoo.exceptions import ValidationError


class IslProductPartnerCode(models.Model):
    """Partner SKU can apply to one partner or to a whole Partner Group."""
    _inherit = 'isl.product.partner.code'

    applies_to = fields.Selection(
        [('partner', "Partner"), ('group', "Partner Group")],
        string="Applies To", required=True, default='partner', tracking=True)
    partner_id = fields.Many2one(required=False, tracking=True)
    partner_group_id = fields.Many2one(
        'isl.partner.group', string="Partner Group", ondelete='restrict', index=True, tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('applies_to') and vals.get('partner_group_id') and not vals.get('partner_id'):
                vals['applies_to'] = 'group'  # imports carry the Partner Group only
            self._isl_clear_other_target(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._isl_clear_other_target(vals)
        return super().write(vals)

    @api.model
    def _isl_clear_other_target(self, vals):
        if vals.get('applies_to') == 'group':
            vals['partner_id'] = False
        elif vals.get('applies_to') == 'partner':
            vals['partner_group_id'] = False

    @api.onchange('applies_to')
    def _onchange_applies_to(self):
        if self.applies_to == 'group':
            self.partner_id = False
        else:
            self.partner_group_id = False

    @api.constrains('applies_to', 'partner_id', 'partner_group_id')
    def _check_target(self):
        for rec in self:
            if rec.applies_to == 'partner' and not rec.partner_id:
                raise ValidationError(self.env._("Select the Partner this SKU applies to."))
            if rec.applies_to == 'group' and not rec.partner_group_id:
                raise ValidationError(self.env._("Select the Partner Group this SKU applies to."))
