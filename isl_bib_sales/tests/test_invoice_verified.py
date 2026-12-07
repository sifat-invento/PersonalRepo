from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoiceVerified(BibSalesCommon):
    """Customer invoice: Draft -> Submit (Ready) -> Verify (Verified, only quantities) -> Confirm (Posted)."""

    def _ready_invoice(self):
        order = self.confirm(self.make_order())
        invoice = order._create_invoices()
        invoice.action_isl_ready()
        return order, invoice

    def _verified_invoice(self):
        order, invoice = self._ready_invoice()
        invoice.action_isl_verify()
        return order, invoice

    def test_verify_from_ready_only(self):
        order = self.confirm(self.make_order())
        invoice = order._create_invoices()
        with self.assertRaises(UserError):
            invoice.action_isl_verify()
        invoice.action_isl_ready()
        number = invoice.name
        invoice.action_isl_verify()
        self.assertEqual(invoice.isl_invoice_status, 'verified')
        self.assertEqual(invoice.state, 'draft')
        self.assertEqual(invoice.name, number)
        with self.assertRaises(UserError):
            invoice.action_isl_verify()

    def test_confirm_only_from_verified(self):
        _order, invoice = self._ready_invoice()
        with self.assertRaises(UserError):
            invoice.action_post()
        invoice.action_isl_verify()
        invoice.action_post()
        self.assertEqual(invoice.isl_invoice_status, 'posted')

    def test_verified_allows_quantity_change(self):
        _order, invoice = self._verified_invoice()
        line = invoice.invoice_line_ids[0]
        invoice.write({'invoice_line_ids': [Command.update(line.id, {'quantity': line.quantity - 1})]})
        self.assertEqual(invoice.isl_invoice_status, 'verified')

    def test_verified_allows_line_removal(self):
        _order, invoice = self._verified_invoice()
        line = invoice.invoice_line_ids[0]
        invoice.write({'invoice_line_ids': [Command.delete(line.id)]})
        self.assertEqual(len(invoice.invoice_line_ids), 1)

    def test_verified_locks_line_fields(self):
        _order, invoice = self._verified_invoice()
        line = invoice.invoice_line_ids[0]
        with self.assertRaises(UserError):
            invoice.write({'invoice_line_ids': [Command.update(line.id, {'price_unit': line.price_unit + 10})]})
        with self.assertRaises(UserError):
            line.discount = 5
        with self.assertRaises(UserError):
            line.product_id = invoice.invoice_line_ids[1].product_id

    def test_verified_blocks_new_lines(self):
        _order, invoice = self._verified_invoice()
        with self.assertRaises(UserError):
            invoice.write({'invoice_line_ids': [Command.create({
                'product_id': invoice.invoice_line_ids[0].product_id.id, 'quantity': 1, 'price_unit': 10})]})

    def test_verified_locks_header(self):
        _order, invoice = self._verified_invoice()
        with self.assertRaises(UserError):
            invoice.invoice_date = invoice.invoice_date.replace(day=1 if invoice.invoice_date.day != 1 else 2)
        with self.assertRaises(UserError):
            invoice.ref = 'changed'

    def test_verified_quantity_from_form(self):
        _order, invoice = self._verified_invoice()
        with Form(invoice) as form:
            with form.invoice_line_ids.edit(0) as line:
                line.quantity = line.quantity - 1
        self.assertEqual(invoice.isl_invoice_status, 'verified')

    def test_mushok_from_verified(self):
        _order, invoice = self._verified_invoice()
        invoice.action_isl_generate_mushok()
        self.assertEqual(invoice.isl_mushok_state, 'generated')

    def test_reset_posted_goes_back_to_ready(self):
        _order, invoice = self._verified_invoice()
        invoice.action_post()
        invoice.button_draft()
        self.assertEqual(invoice.isl_invoice_status, 'ready')


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestSaleInvoiceStatus(BibSalesCommon):
    """Sale order is Fully Invoiced only once its invoice is posted."""

    def test_order_fully_invoiced_only_on_post(self):
        order = self.confirm(self.make_order())
        self.assertEqual(order.invoice_status, 'to invoice')
        invoice = order._create_invoices()
        self.assertEqual(order.invoice_status, 'to invoice')
        invoice.action_isl_ready()
        self.assertEqual(order.invoice_status, 'to invoice')
        invoice.action_isl_verify()
        self.assertEqual(order.invoice_status, 'to invoice')
        invoice.action_post()
        self.assertEqual(order.invoice_status, 'invoiced')
        invoice.button_draft()
        self.assertEqual(order.invoice_status, 'to invoice')
        invoice.button_cancel()
        self.assertEqual(order.invoice_status, 'to invoice')

    def test_unposted_invoice_still_blocks_second_invoice(self):
        order = self.confirm(self.make_order())
        order._create_invoices()
        with self.assertRaises(UserError):
            order._create_invoices()
