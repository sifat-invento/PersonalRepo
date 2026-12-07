from odoo import fields, models


class SaleReport(models.Model):
    _inherit = 'sale.report'

    # Sales BRD 5.13: analysis by Customer Department, Customer Group, Partner Group, Brand
    isl_customer_department_id = fields.Many2one('hr.department', string="Customer Department", readonly=True)
    isl_customer_group_id = fields.Many2one('isl.customer.group', string="Customer Group", readonly=True)
    isl_partner_group_id = fields.Many2one('isl.partner.group', string="Partner Group", readonly=True)
    isl_brand_group_id = fields.Many2one('isl.brand.group', string="Brand Group", readonly=True)
    isl_brand_id = fields.Many2one('isl.brand', string="Brand", readonly=True)
    isl_order_type = fields.Selection(
        [('sale', "Sales Order"), ('consignment', "Consignment Order")], string="Order Type", readonly=True)

    def _select_additional_fields(self):
        res = super()._select_additional_fields()
        res.update({
            'isl_customer_department_id': 's.isl_customer_department_id',
            'isl_customer_group_id': 's.isl_customer_group_id',
            'isl_partner_group_id': 's.isl_partner_group_id',
            'isl_brand_group_id': 't.isl_brand_group_id',
            'isl_brand_id': 't.isl_brand_id',
            'isl_order_type': 's.isl_order_type',
        })
        return res

    def _group_by_sale(self):
        return super()._group_by_sale() + """,
            s.isl_customer_department_id,
            s.isl_customer_group_id,
            s.isl_partner_group_id,
            t.isl_brand_group_id,
            t.isl_brand_id,
            s.isl_order_type"""
