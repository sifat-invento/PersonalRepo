from odoo import fields, models
from odoo.tools import SQL


class PurchaseReport(models.Model):
    _inherit = 'purchase.report'

    isl_brand_group_id = fields.Many2one('isl.brand.group', string="Brand Group", readonly=True)
    isl_brand_id = fields.Many2one('isl.brand', string="Brand", readonly=True)

    def _select(self) -> SQL:
        return SQL("%s, t.isl_brand_group_id AS isl_brand_group_id, t.isl_brand_id AS isl_brand_id", super()._select())

    def _group_by(self) -> SQL:
        return SQL("%s, t.isl_brand_group_id, t.isl_brand_id", super()._group_by())
