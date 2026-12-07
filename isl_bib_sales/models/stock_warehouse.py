from odoo import fields, models


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    isl_consignment = fields.Boolean(
        string="Consignment Warehouse", default=False,
        help="Sales Orders (not Consignment Orders) of customers holding a consignment location are "
             "delivered from this warehouse and validated directly on the transfer, without a trip.")
