from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPurchase(TransactionCase):
    """Purchase BRD: vendor master check, unit price rule, cancel after receipt."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(user=cls.env.ref('base.user_admin'))
        cls.group = cls.env['isl.partner.group'].create({'name': 'Test Vendor Group'})
        cls.vendor = cls.env['res.partner'].create({
            'name': 'Complete Vendor', 'is_company': True, 'street': 'Tejgaon', 'phone': '+880100',
            'email': 'vendor@example.com', 'isl_partner_group_id': cls.group.id})
        cls.env['res.partner'].create({'name': 'Vendor Contact', 'parent_id': cls.vendor.id, 'type': 'contact'})
        cls.product = cls.env['product.product'].create({'name': 'Bought', 'is_storable': True, 'standard_price': 50})
        cls.free_product = cls.env['product.product'].create({'name': 'Sample', 'is_storable': True, 'standard_price': 0})

    def _po(self, vendor=None, product=None, price=40.0):
        return self.env['purchase.order'].create({
            'partner_id': (vendor or self.vendor).id,
            'order_line': [Command.create({'product_id': (product or self.product).id, 'product_qty': 5, 'price_unit': price})]})

    def test_vendor_code_on_first_po(self):
        po = self._po()
        self.assertTrue(po.partner_id.supplier_rank)
        self.assertRegex(po.partner_id.isl_vendor_code, r'^V\d{6}$')

    def test_confirm_requires_complete_vendor(self):
        incomplete = self.env['res.partner'].create({'name': 'Half Vendor', 'is_company': True, 'isl_partner_group_id': self.group.id})
        with self.assertRaises(UserError):
            self._po(vendor=incomplete).button_confirm()

    def test_zero_price_only_for_zero_cost_products(self):
        with self.assertRaises(UserError):
            self._po(price=0).button_confirm()
        po = self._po(product=self.free_product, price=0)
        po.button_confirm()
        self.assertEqual(po.state, 'purchase')

    def test_negative_price_blocked(self):
        with self.assertRaises(UserError):
            self._po(price=-1).button_confirm()

    def test_cancel_blocked_after_receipt(self):
        po = self._po()
        po.button_confirm()
        receipt = po.picking_ids
        receipt.move_ids.quantity = 5
        receipt.move_ids.picked = True
        receipt.button_validate()
        with self.assertRaises(UserError):
            po.button_cancel()

    def test_cancel_allowed_before_receipt(self):
        po = self._po()
        po.button_confirm()
        po.button_cancel()
        self.assertEqual(po.state, 'cancel')

    def test_smoke_reports_load(self):
        for xmlid in ('isl_bib_purchase.isl_action_product_purchase_details', 'isl_bib_purchase.isl_action_purchase_price_history'):
            action = self.env.ref(xmlid)
            self.env[action.res_model].search([], limit=1)
            self.env[action.res_model].get_view(view_type='list')
