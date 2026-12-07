from odoo import fields, models


class ResPartnerBank(models.Model):
    _inherit = 'res.partner.bank'

    clearing_number = fields.Char(string="Routing Number")
    isl_branch_name = fields.Char(string="Branch Name")
