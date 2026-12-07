from odoo import api, fields, models


class IslProductPartnerCode(models.Model):
    """Partner Reference / SKU: the customer- or partner-specific code of a BIB product.
    Supplements, never replaces, the BIB internal SKU (SAL-BR-006)."""
    _name = 'isl.product.partner.code'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = "Partner Product Reference / SKU"
    _order = 'partner_id, id'
    _rec_name = 'code'

    product_tmpl_id = fields.Many2one(
        'product.template', string="Product", required=True, ondelete='cascade', index=True, tracking=True)
    partner_id = fields.Many2one(
        'res.partner', string="Partner", required=True, ondelete='restrict', index=True,
        domain="[('parent_id', '=', False)]", tracking=True)
    code = fields.Char(string="Partner SKU", required=True, tracking=True)
    name = fields.Char(string="Partner Product Name", tracking=True)

    @api.model
    def load(self, fields, data):
        """Import: the Product column takes a product name, Internal Reference or barcode.
        A name shared by several products applies the SKU to each of them."""
        if 'product_tmpl_id' in fields and data:
            fields, data, errors = self._isl_expand_product_names(fields, data)
            if errors:
                return {'ids': False, 'messages': errors, 'nextrow': 0}
        return super().load(fields, data)

    @api.model
    def _isl_expand_product_names(self, fields, data):
        idx = fields.index('product_tmpl_id')
        names = {str(row[idx]).strip() for row in data if row[idx] and str(row[idx]).strip()}
        by_name = {}
        for tmpl in self.env['product.template'].search([('name', 'in', list(names))]):
            by_name.setdefault(tmpl.name, []).append(tmpl.id)
        by_code, by_barcode = {}, {}
        for variant in self.env['product.product'].search(
                ['|', ('default_code', 'in', list(names)), ('barcode', 'in', list(names))]):
            for key, index in ((variant.default_code, by_code), (variant.barcode, by_barcode)):
                if key in names and variant.product_tmpl_id.id not in index.setdefault(key, []):
                    index[key].append(variant.product_tmpl_id.id)
        new_fields = list(fields)
        new_fields[idx] = 'product_tmpl_id/.id'
        new_data, errors = [], []
        for number, row in enumerate(data):
            name = str(row[idx] or '').strip()
            matches = by_name.get(name) or by_code.get(name) or by_barcode.get(name)
            if not matches and name:
                found = self.env['product.template'].name_search(name, limit=2)
                matches = [found[0][0]] if len(found) == 1 else []
            if not matches:
                errors.append({
                    'type': 'error', 'record': number, 'field': 'product_tmpl_id',
                    'message': self.env._("Product '%s' not found.", name),
                    'rows': {'from': number, 'to': number}})
                continue
            for tmpl_id in matches:
                new_row = list(row)
                new_row[idx] = str(tmpl_id)
                new_data.append(new_row)
        return new_fields, new_data, errors
