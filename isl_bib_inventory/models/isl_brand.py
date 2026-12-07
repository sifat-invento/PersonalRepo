from odoo import api, fields, models
from odoo.exceptions import UserError


class IslBrandGroup(models.Model):
    _name = 'isl.brand.group'
    _description = "Brand Group"
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    brand_ids = fields.One2many('isl.brand', 'brand_group_id', string="Brands")

    _name_uniq = models.Constraint('UNIQUE(name)', "Brand Group already exists.")

    @api.ondelete(at_uninstall=False)
    def _unlink_except_referenced(self):
        Template = self.env['product.template'].with_context(active_test=False)
        for group in self:
            if group.with_context(active_test=False).brand_ids or Template.search_count([('isl_brand_group_id', '=', group.id)], limit=1):
                raise UserError(self.env._("%s is used on brands or products. Archive it instead.", group.display_name))


class IslBrand(models.Model):
    _name = 'isl.brand'
    _description = "Brand"
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    brand_group_id = fields.Many2one('isl.brand.group', string="Brand Group", ondelete='restrict')

    _name_uniq = models.Constraint('UNIQUE(name)', "Brand already exists.")

    @api.ondelete(at_uninstall=False)
    def _unlink_except_referenced(self):
        Template = self.env['product.template'].with_context(active_test=False)
        for brand in self:
            if Template.search_count([('isl_brand_id', '=', brand.id)], limit=1):
                raise UserError(self.env._("%s is used on products. Archive it instead.", brand.display_name))
