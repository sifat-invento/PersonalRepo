from datetime import date

from odoo import Command
from odoo.tests import TransactionCase


class SyncExportCommon(TransactionCase):
    """Shared fixture: one isl partner group and two customers, plus helpers that post customer invoices
    through the BIB workflow (Submit -> Ready -> Verify -> Confirm)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        cls.partner_group = env['isl.partner.group'].create({
            'name': 'Sync Test Group', 'code': 'SYNC-TG', 'street': 'Road 1', 'city': 'Dhaka',
            'country_id': env.ref('base.bd').id, 'bin': 'BIN-SYNC'})
        cls.customer_group = env['isl.customer.group'].create({'name': 'Sync Test Retail'})
        cls.department = env['hr.department'].create({'name': 'Sync Test Sales'})
        cls.customer = cls._make_customer('Sync Customer One')
        cls.customer_two = cls._make_customer('Sync Customer Two')

    @classmethod
    def _make_customer(cls, name, **vals):
        return cls.env['res.partner'].create(dict({
            'name': name, 'is_company': True, 'customer_rank': 1,
            'email': '%s@example.com' % name.replace(' ', '').lower(), 'phone': '+8801711000001',
            'isl_partner_group_id': cls.partner_group.id,
            'isl_customer_group_id': cls.customer_group.id,
            'isl_customer_department_id': cls.department.id,
        }, **vals))

    def _post_invoice(self, partner=None, amount=1000.0, invoice_date=date(2026, 11, 1)):
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': (partner or self.customer).id,
            'invoice_date': invoice_date,
            'invoice_line_ids': [Command.create({'name': 'Service', 'quantity': 1, 'price_unit': amount})],
        })
        move.action_isl_ready()
        move.action_isl_verify()
        move.action_post()
        return move

    def _export(self, **kwargs):
        return self.env['isl.invoice.sync.source'].export_posted_invoices(**kwargs)
