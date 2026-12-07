from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestSaleRequisition(BibSalesCommon):
    """Sales BRD 5.5: Submit -> (Margin Review for departments that require it) -> Requisition -> Confirm."""

    def test_submit_without_margin_review_goes_to_requisition(self):
        order = self.make_order()
        order.action_isl_submit()
        self.assertEqual(order.isl_req_state, 'requisition')
        self.assertEqual(order.order_line.mapped('isl_requested_qty'), order.order_line.mapped('product_uom_qty'))

    def test_department_with_margin_review_goes_to_review(self):
        order = self.make_order(customer=self.customer_ns)
        order.action_isl_submit()
        self.assertEqual(order.isl_req_state, 'in_review')
        order.action_isl_approve_margin()
        self.assertEqual(order.isl_req_state, 'requisition')

    def test_in_review_order_holds_stock(self):
        """An order In Review holds its stock like one In Requisition: it shows as Requisitioned and
        other orders cannot take it."""
        free = self.prod_a.with_context(warehouse_id=self.wh.id).free_qty
        review = self.make_order(customer=self.customer_ns, lines=[(self.prod_a, free - 5)])
        review.action_isl_submit()
        self.assertEqual(review.isl_req_state, 'in_review')
        product = self.prod_a.with_context(warehouse_id=self.wh.id)
        self.assertEqual(product.isl_requisitioned_qty, free - 5)
        self.assertEqual(product.isl_available_qty, 5)
        other = self.make_order(lines=[(self.prod_a, 10)])
        self.assertEqual(other.order_line.isl_available_qty, 5)
        with self.assertRaises(UserError):
            other.action_isl_submit()
        review._isl_reject("Margin too low")
        self.assertEqual(self.prod_a.with_context(warehouse_id=self.wh.id).isl_requisitioned_qty, 0)

    def test_confirm_requires_requisition(self):
        order = self.make_order()
        with self.assertRaises(UserError):
            order.action_confirm()
        order.action_isl_submit()
        order.action_confirm()
        self.assertEqual(order.state, 'sale')

    def test_reject_returns_to_draft_with_note(self):
        order = self.make_order(customer=self.customer_ns)
        order.action_isl_submit()
        order._isl_reject("Margin too low")
        self.assertEqual(order.isl_req_state, 'draft')
        self.assertEqual(order.isl_rejection_note, "Margin too low")

    def test_reset_to_draft(self):
        order = self.make_order()
        order.action_isl_submit()
        order.action_isl_reset_draft()
        self.assertEqual(order.isl_req_state, 'draft')

    def test_submit_requires_products(self):
        order = self.make_order(lines=[(self.prod_a, 1)])
        order.order_line.unlink()
        with self.assertRaises(UserError):
            order.action_isl_submit()

    def test_submit_blocked_when_stock_not_available(self):
        order = self.make_order(lines=[(self.prod_a, 999999)])
        with self.assertRaises(UserError):
            order.action_isl_submit()

    def test_department_without_requisition_review_needs_no_operations(self):
        self.dept_fmcg.isl_requisition_review = False
        order = self.make_order()
        self.assertFalse(order._isl_needs_requisition_review())
        self.dept_fmcg.isl_requisition_review = True
        self.assertTrue(order._isl_needs_requisition_review())


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestSaleRules(BibSalesCommon):

    def test_payment_term_required(self):
        order = self.make_order()
        order.payment_term_id = False
        with self.assertRaises(UserError):
            order.action_isl_submit()

    def test_customer_po_required(self):
        self.customer_fmcg.isl_po_required = True
        order = self.make_order(client_order_ref=False)
        with self.assertRaises(UserError):
            order.action_isl_submit()
        order.client_order_ref = 'PO-1'
        order.action_isl_submit()
        self.assertEqual(order.isl_req_state, 'requisition')

    def test_tester_only_order_needs_no_po(self):
        self.customer_fmcg.isl_po_required = True
        order = self.make_order(lines=[(self.prod_tester, 2)], client_order_ref=False)
        order._isl_check_customer_po()  # no error: tester items only

    def test_mixed_tester_order_needs_po(self):
        self.customer_fmcg.isl_po_required = True
        order = self.make_order(lines=[(self.prod_tester, 2), (self.prod_a, 1)], client_order_ref=False)
        with self.assertRaises(UserError):
            order._isl_check_customer_po()

    def test_customer_po_unique_across_all_orders(self):
        first = self.make_order(client_order_ref='PO-UNIQ-1')
        with self.assertRaises(ValidationError):
            self.make_order(customer=self.customer_ns, client_order_ref=' po-uniq-1 ')
        second = self.make_order(client_order_ref='PO-UNIQ-2')
        with self.assertRaises(ValidationError):
            second.client_order_ref = 'Po-Uniq-1'

    def test_cancelled_order_frees_customer_po(self):
        first = self.make_order(client_order_ref='PO-UNIQ-3')
        first._action_cancel()
        second = self.make_order(client_order_ref='PO-UNIQ-3')
        with self.assertRaises(ValidationError):
            first.action_draft()
        self.assertEqual(second.client_order_ref, 'PO-UNIQ-3')

    def test_orders_without_customer_po_do_not_clash(self):
        self.make_order(client_order_ref=False)
        self.make_order(client_order_ref=False)

    def test_customer_vat_replaces_product_tax(self):
        self.customer_fmcg.isl_sale_tax_id = self.vat15
        order = self.make_order()
        # the customer's declared VAT, mapped by the order's fiscal position like any tax
        self.assertEqual(order.order_line.tax_ids, order.fiscal_position_id.map_tax(self.vat15))

    def test_customer_becomes_customer_with_code_on_first_order(self):
        partner = self.env['res.partner'].create({
            'name': 'Walk-in Ltd', 'is_company': True, 'isl_partner_group_id': self.group_a.id})
        self.assertFalse(partner.isl_customer_code)
        self.make_order(customer=partner)
        self.assertTrue(partner.customer_rank)
        self.assertTrue(partner.isl_customer_code.startswith('C'))

    def test_department_and_groups_copied_on_order(self):
        order = self.make_order()
        self.assertEqual(order.isl_customer_department_id, self.dept_fmcg)
        self.assertEqual(order.isl_partner_group_id, self.group_a)
