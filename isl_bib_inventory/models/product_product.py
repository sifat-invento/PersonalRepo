from odoo import api, models
from odoo.fields import Domain
from odoo.exceptions import ValidationError


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.constrains('default_code', 'active')
    def _check_isl_unique_default_code(self):
        # INV-FR-004: each active product keeps a unique SKU (Internal Reference).
        for product in self.filtered(lambda p: p.active and p.default_code):
            duplicate = self.search([
                ('id', '!=', product.id),
                ('default_code', '=', product.default_code),
                ('active', '=', True),
            ], limit=1)
            if duplicate:
                raise ValidationError(self.env._(
                    "SKU %(sku)s is already used by %(product)s.",
                    sku=product.default_code, product=duplicate.display_name))

    def _search_display_name(self, operator, value):
        """Like vendor codes in standard Odoo: with a customer in context (sales order lines),
        the customer's own product code / name finds the BIB product (SAL-FR-005)."""
        domain = super()._search_display_name(operator, value)
        partner_id = self.env.context.get('partner_id')
        if not partner_id or operator in Domain.NEGATIVE_OPERATORS or not value:
            return domain
        partner = self.env['res.partner'].browse(partner_id).commercial_partner_id
        codes = self.env['isl.product.partner.code']._search([
            ('partner_id', '=', partner.id),
            '|', ('code', operator, value), ('name', operator, value),
        ])
        return Domain.OR([domain, [('product_tmpl_id', 'in', codes.subselect('product_tmpl_id'))]])


    @api.model
    def name_search(self, name='', domain=None, operator='ilike', limit=100):
        result = super().name_search(name, domain, operator, limit)
        partner_id = self.env.context.get('partner_id')
        if not name or not partner_id or operator in Domain.NEGATIVE_OPERATORS:
            return result
        found = {r[0] for r in result}
        partner = self.env['res.partner'].browse(partner_id).commercial_partner_id
        codes = self.env['isl.product.partner.code'].search([
            ('partner_id', '=', partner.id), '|', ('code', operator, name), ('name', operator, name)])
        extra = self.search(Domain.AND([Domain(domain or Domain.TRUE),
                                        [('product_tmpl_id', 'in', codes.product_tmpl_id.ids), ('id', 'not in', list(found))]]),
                            limit=limit)
        return result + [(p.id, p.display_name) for p in extra]
