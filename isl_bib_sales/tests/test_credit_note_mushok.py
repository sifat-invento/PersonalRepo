from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BibSalesCommon

REPORT_67 = 'isl_bib_sales.action_report_isl_mushok_67'


class CreditNoteMushokCommon(BibSalesCommon):

    def posted_invoice(self):
        order = self.confirm(self.make_order())
        invoice = order._create_invoices()
        invoice.action_isl_ready()
        invoice.action_isl_verify()
        invoice.action_post()
        return invoice

    def credit_note(self, invoice, reason='Damaged in transit', quantity=None, post=True):
        wizard = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({
                'reason': reason, 'journal_id': invoice.journal_id.id})
        refund = self.env['account.move'].browse(wizard.refund_moves()['res_id'])
        if quantity is not None:
            line = refund.invoice_line_ids.filtered(lambda l: l.product_id == self.prod_a)
            refund.write({'invoice_line_ids': [Command.update(line.id, {'quantity': quantity})]})
        if post:
            refund.action_post()
        return refund


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestCreditNoteMushok67(CreditNoteMushokCommon):
    """Sales BRD SAL-OP-002: a customer credit note is covered by Mushok 6.7 (NBR credit note)."""

    def test_generate_gives_67_number(self):
        refund = self.credit_note(self.posted_invoice())
        refund.action_isl_generate_mushok()
        self.assertEqual(refund.isl_mushok_state, 'generated')
        self.assertTrue(refund.isl_mushok_number.startswith('Mushak-6.7-'))
        self.assertTrue(refund.isl_mushok_issue_datetime)

    def test_generate_prints_67(self):
        refund = self.credit_note(self.posted_invoice())
        action = refund.with_context(discard_logo_check=True).action_isl_generate_mushok()
        self.assertEqual(action['report_name'], 'isl_bib_sales.report_isl_mushok_67')

    def test_regenerate_keeps_number(self):
        refund = self.credit_note(self.posted_invoice())
        refund.action_isl_generate_mushok()
        number = refund.isl_mushok_number
        refund.action_isl_generate_mushok()
        self.assertEqual(refund.isl_mushok_state, 'regenerated')
        self.assertEqual(refund.isl_mushok_number, number)

    def test_only_posted_credit_note(self):
        refund = self.credit_note(self.posted_invoice(), post=False)
        with self.assertRaises(UserError):
            refund.action_isl_generate_mushok()

    def test_invoice_and_credit_note_not_together(self):
        invoice = self.posted_invoice()
        refund = self.credit_note(invoice)
        with self.assertRaises(UserError):
            (invoice | refund).action_isl_generate_mushok()

    def test_invoice_keeps_63(self):
        invoice = self.posted_invoice()
        invoice.action_isl_generate_mushok()
        self.assertTrue(invoice.isl_mushok_number.startswith('Mushak-6.3-'))
        action = invoice.with_context(discard_logo_check=True).action_isl_generate_mushok()
        self.assertEqual(action['report_name'], 'isl_bib_sales.report_isl_mushok_63')

    def test_67_values_partial_credit(self):
        invoice = self.posted_invoice()
        invoice.action_isl_generate_mushok()
        refund = self.credit_note(invoice, quantity=3)
        refund.action_isl_generate_mushok()
        m = refund._isl_mushok_67_values()
        self.assertEqual(m['number'], refund.isl_mushok_number)
        self.assertEqual(m['buyer_name'], 'Test Group A')
        self.assertEqual(len(m['lines']), 2)
        pasta = next(line for line in m['lines'] if line['name'] == 'Test Pasta')
        self.assertEqual(pasta['invoice_number'], invoice.isl_mushok_number)
        self.assertEqual(pasta['invoice_date'], invoice.invoice_date.strftime('%d-%m-%Y'))
        self.assertEqual(pasta['reason'], 'Damaged in transit')
        self.assertEqual((pasta['orig_qty'], pasta['qty']), ('10', '3'))
        self.assertEqual((pasta['orig_value'], pasta['value']), ('TK 1,000.00', 'TK 300.00'))
        orig = invoice.invoice_line_ids.filtered(lambda l: l.product_id == self.prod_a)
        line = refund.invoice_line_ids.filtered(lambda l: l.product_id == self.prod_a)
        self.assertEqual((pasta['orig_vat'], pasta['vat']), (
            'TK {:,.2f}'.format(orig.price_total - orig.price_subtotal),
            'TK {:,.2f}'.format(line.price_total - line.price_subtotal)))
        self.assertEqual(m['value'], 'TK {:,.2f}'.format(refund.amount_untaxed))
        self.assertEqual(m['vat'], 'TK {:,.2f}'.format(refund.amount_tax))

    def test_67_values_invoice_without_63(self):
        invoice = self.posted_invoice()
        m = self.credit_note(invoice)._isl_mushok_67_values()
        self.assertEqual(m['lines'][0]['invoice_number'], invoice.name)


@tagged('post_install', '-at_install', 'bib', 'bib_smoke')
class TestCreditNoteMushok67Smoke(CreditNoteMushokCommon):

    def test_sequence_and_report_render(self):
        self.assertTrue(self.env['ir.sequence'].search([('code', '=', 'isl.mushok.67')]))
        refund = self.credit_note(self.posted_invoice())
        refund.action_isl_generate_mushok()
        html = self.env['ir.actions.report']._render_qweb_html(REPORT_67, refund.ids)[0].decode()
        self.assertIn(refund.isl_mushok_number, html)
        self.assertIn('মূসক-৬.৭', html)
        self.assertIn('Damaged in transit', html)
        self.env['account.move'].with_context(default_move_type='out_refund').get_view(
            self.env.ref('account.view_out_credit_note_tree').id, 'list')
