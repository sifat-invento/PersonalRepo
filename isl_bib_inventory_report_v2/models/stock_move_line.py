from odoo import models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    # The inventory reports read done move lines entering or leaving a set of locations, per product, up to a date.
    _isl_done_src_idx = models.Index("(location_id, product_id, date) WHERE state = 'done'")
    _isl_done_dest_idx = models.Index("(location_dest_id, product_id, date) WHERE state = 'done'")
