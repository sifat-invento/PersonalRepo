from odoo import fields, models


class StockLot(models.Model):
    _inherit = 'stock.lot'

    isl_mfg_date = fields.Date(string="Manufacturing Date")
