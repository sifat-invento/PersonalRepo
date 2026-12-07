from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoiceReady(BibSalesCommon):
    """Customer invoice: Draft -> Submit (Ready, numbered) -> Confirm; Mushok 6.3 from Ready / posted."""

    def _invoice(self):
        order = self.confirm(self.make_order())
        return order._create_invoices()

    def test_submit_gives_number_and_ready(self):
        invoice = self._invoice()
        self.assertEqual(invoice.isl_invoice_status, 'draft')
        invoice.action_isl_ready()
        self.assertEqual(invoice.isl_invoice_status, 'ready')
        self.assertTrue(invoice.name and invoice.name != '/')
        self.assertEqual(invoice.state, 'draft')

    def test_confirm_blocked_in_draft_and_keeps_number(self):
        invoice = self._invoice()
        with self.assertRaises(UserError):
            invoice.action_post()
        invoice.action_isl_ready()
        number = invoice.name
        invoice.action_isl_verify()
        invoice.action_post()
        self.assertEqual(invoice.isl_invoice_status, 'posted')
        self.assertEqual(invoice.name, number)

    def test_ready_only_from_draft(self):
        invoice = self._invoice()
        invoice.action_isl_ready()
        with self.assertRaises(UserError):
            invoice.action_isl_ready()

    def test_mushok_from_ready_invoice(self):
        invoice = self._invoice()
        with self.assertRaises(UserError):
            invoice._isl_check_mushok_allowed()
        invoice.action_isl_ready()
        invoice.action_isl_generate_mushok()
        self.assertEqual(invoice.isl_mushok_state, 'generated')
        self.assertTrue(invoice.isl_mushok_number)
        self.assertTrue(invoice.isl_mushok_issue_datetime)
        number = invoice.isl_mushok_number
        invoice.action_isl_generate_mushok()
        self.assertEqual(invoice.isl_mushok_state, 'regenerated')
        self.assertEqual(invoice.isl_mushok_number, number, "Regeneration keeps the challan number")

    def test_mushok_needs_regeneration_after_change(self):
        invoice = self._invoice()
        invoice.action_isl_ready()
        invoice.action_isl_generate_mushok()
        line = invoice.invoice_line_ids[0]
        invoice.write({'invoice_line_ids': [Command.update(line.id, {'quantity': line.quantity - 1})]})
        self.assertEqual(invoice.isl_mushok_state, 'to_regenerate')
        self.assertIn('isl_mushok_outdated', invoice._get_alerts())
        invoice.action_isl_generate_mushok()
        self.assertEqual(invoice.isl_mushok_state, 'regenerated')
        self.assertNotIn('isl_mushok_outdated', invoice._get_alerts())

    def test_mushok_values(self):
        invoice = self._invoice()
        invoice.action_isl_ready()
        invoice.action_isl_generate_mushok()
        values = invoice._isl_mushok_63_values()
        self.assertEqual(values['buyer_name'], self.group_a.name, "Buyer on the challan is the Partner Group")
        self.assertEqual(len(values['lines']), 2)
        self.assertEqual(values['number'], invoice.isl_mushok_number)


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoicePrintTitle(BibSalesCommon):

    def test_printed_invoice_never_says_draft(self):
        invoice = self.confirm(self.make_order())._create_invoices()
        self.assertEqual(invoice.state, 'draft')
        for state_step in ('draft', 'posted'):
            if state_step == 'posted':
                invoice.action_isl_ready()
                invoice.action_isl_verify()
                invoice.action_post()
            html = self.env['ir.actions.report']._render_qweb_html(
                'account.report_invoice', invoice.ids)[0].decode()
            self.assertNotIn('Draft', html)
            self.assertIn('Invoice', html)


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoiceListStatus(BibSalesCommon):
    """Invoice list Status column = standard, plus the Ready and Verified steps."""

    def test_status_column_follows_invoice_steps(self):
        invoice = self.confirm(self.make_order())._create_invoices()
        self.assertEqual(invoice.status_in_payment, 'draft')
        invoice.action_isl_ready()
        invoice.invalidate_recordset(['status_in_payment'])
        self.assertEqual(invoice.status_in_payment, 'ready')
        invoice.action_isl_verify()
        invoice.invalidate_recordset(['status_in_payment'])
        self.assertEqual(invoice.status_in_payment, 'verified')
        invoice.action_post()
        invoice.invalidate_recordset(['status_in_payment'])
        self.assertEqual(invoice.status_in_payment, 'posted')  # standard behaviour after posting

    def test_list_grouping_by_status_counts_ready_and_verified(self):
        ready = self.confirm(self.make_order())._create_invoices()
        ready.action_isl_ready()
        verified = self.confirm(self.make_order(customer=self.customer_fmcg_2))._create_invoices()
        verified.action_isl_ready()
        verified.action_isl_verify()
        self.env.flush_all()
        groups = dict(self.env['account.move']._read_group(
            [('id', 'in', (ready | verified).ids)], groupby=['status_in_payment'], aggregates=['__count']))
        self.assertEqual(groups, {'ready': 1, 'verified': 1})
