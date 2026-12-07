from odoo import fields, models


class HrDepartment(models.Model):
    _inherit = 'hr.department'

    # Sales flow of the customers of this department (Sales BRD 5.5)
    isl_margin_review = fields.Boolean(
        string="Margin Review",
        help="Submitted quotations first wait for a Margin Approver before going to requisition.")
    isl_requisition_review = fields.Boolean(
        string="Requisition Confirmation by Sales Operations", default=True,
        help="Only Sales Operations can confirm requisitions. When off, the salesperson confirms them.")
