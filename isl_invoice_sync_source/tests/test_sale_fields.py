from odoo.tests import tagged

from odoo.addons.isl_bib_sales.tests.common import BibSalesCommon

from .common import SyncExportCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPayloadSaleFields(BibSalesCommon):
    """The push payload carries the Sale Order number and the Customer PO Reference of the invoiced orders."""

    def _posted_invoice(self, order):
        invoice = order._create_invoices()
        invoice.action_isl_ready()
        invoice.action_isl_verify()
        invoice.action_post()
        return invoice

    def _payload(self, move):
        return self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])._sync_push_payload()

    def test_sale_order_and_customer_po_are_sent(self):
        order = self.confirm(self.make_order(client_order_ref='PO-CUST-77'))
        payload = self._payload(self._posted_invoice(order))
        self.assertEqual(payload['sale_order'], order.name)
        self.assertEqual(payload['customer_po'], 'PO-CUST-77')

    def test_customer_po_comes_from_the_order_not_the_invoice_reference(self):
        order = self.confirm(self.make_order(client_order_ref='PO-CUST-78'))
        invoice = order._create_invoices()
        invoice.ref = 'SOMETHING-ELSE'
        invoice.action_isl_ready()
        invoice.action_isl_verify()
        invoice.action_post()
        self.assertEqual(self._payload(invoice)['customer_po'], 'PO-CUST-78')

    def test_order_without_customer_po_sends_false(self):
        order = self.confirm(self.make_order(client_order_ref=False))
        payload = self._payload(self._posted_invoice(order))
        self.assertEqual(payload['sale_order'], order.name)
        self.assertFalse(payload['customer_po'])


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPayloadWithoutSaleOrder(SyncExportCommon):

    def test_direct_invoice_sends_no_sale_order_or_po(self):
        move = self._post_invoice(amount=500.0)
        payload = self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])._sync_push_payload()
        self.assertFalse(payload['sale_order'])
        self.assertFalse(payload['customer_po'])
