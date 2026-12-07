from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    isl_partner_code_ids = fields.One2many(
        'isl.product.partner.code', 'product_tmpl_id', string="Partner Reference / SKU")
    isl_brand_group_id = fields.Many2one(
        'isl.brand.group', string="Brand Group", ondelete='restrict', index=True)
    isl_brand_id = fields.Many2one(
        'isl.brand', string="Brand", ondelete='restrict', index=True,
        domain="['|', ('brand_group_id', '=', False), ('brand_group_id', '=?', isl_brand_group_id)]")
    isl_product_line_id = fields.Many2one(
        'isl.product.classification', string="Model / Product Line", ondelete='restrict',
        domain="[('classification_type', '=', 'product_line')]")
    isl_class_id = fields.Many2one(
        'isl.product.classification', string="Class", ondelete='restrict',
        domain="[('classification_type', '=', 'class')]")
    isl_item_type_id = fields.Many2one(
        'isl.product.classification', string="Item Type", ondelete='restrict',
        domain="[('classification_type', '=', 'item_type')]")
    isl_gender_id = fields.Many2one(
        'isl.product.classification', string="Gender", ondelete='restrict',
        domain="[('classification_type', '=', 'gender')]")
    isl_theme_id = fields.Many2one(
        'isl.product.classification', string="Theme", ondelete='restrict',
        domain="[('classification_type', '=', 'theme')]")
    isl_size_id = fields.Many2one(
        'isl.product.classification', string="Size", ondelete='restrict',
        domain="[('classification_type', '=', 'size')]")
    isl_color_id = fields.Many2one(
        'isl.product.classification', string="Color", ondelete='restrict',
        domain="[('classification_type', '=', 'color')]")
    isl_status_id = fields.Many2one(
        'isl.product.classification', string="Product Status", ondelete='restrict',
        domain="[('classification_type', '=', 'status')]")
    isl_use_mfg_date = fields.Boolean(
        string="Manufacturing Date Tracking",
        help="Manufacturing Date must be recorded on the Lot/Batch when this product is received.")

    @api.onchange('isl_brand_id')
    def _onchange_isl_brand(self):
        if self.isl_brand_id.brand_group_id:
            self.isl_brand_group_id = self.isl_brand_id.brand_group_id
