from odoo import fields, models


class StockLocation(models.Model):
    _inherit = 'stock.location'

    isl_stock_use = fields.Selection(
        [('usable', "Usable"), ('staging', "Staging"), ('unusable', "Unusable")],
        string="Stock Use", default='usable', required=True,
        help="Warehouse Register: Staging = picked stock waiting for dispatch (Output, In Transit); "
             "Unusable = QC failed, damaged, returned or expired stock.")
