from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    isl_default_code = fields.Char(related='product_id.default_code', string="SKU")
    isl_barcode = fields.Char(related='product_id.barcode', string="Barcode")
