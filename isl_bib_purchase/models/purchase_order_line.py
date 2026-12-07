from odoo import fields, models


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    isl_default_code = fields.Char(related='product_id.default_code', string="SKU")
    isl_barcode = fields.Char(related='product_id.barcode', string="Barcode")
