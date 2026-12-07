from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPartnerSku(BibSalesCommon):
    """Partner SKU can be set per Partner or per Partner Group; a partner code wins over a group code."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Code = cls.env['isl.product.partner.code']
        cls.tmpl = cls.prod_a.product_tmpl_id

    def _sku(self, customer=None):
        order = self.make_order(customer=customer, lines=[(self.prod_a, 1)])
        return order.order_line.isl_partner_sku

    def test_partner_wise_code(self):
        self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'partner',
                          'partner_id': self.customer_fmcg.id, 'code': 'P-1'})
        self.assertEqual(self._sku(), 'P-1')
        self.assertFalse(self._sku(self.customer_fmcg_2))

    def test_group_wise_code(self):
        self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'group',
                          'partner_group_id': self.group_a.id, 'code': 'G-1'})
        self.assertEqual(self._sku(), 'G-1')
        self.assertEqual(self._sku(self.customer_fmcg_2), 'G-1')

    def test_partner_code_beats_group_code(self):
        self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'group',
                          'partner_group_id': self.group_a.id, 'code': 'G-1'})
        self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'partner',
                          'partner_id': self.customer_fmcg.id, 'code': 'P-1'})
        self.assertEqual(self._sku(), 'P-1')
        self.assertEqual(self._sku(self.customer_fmcg_2), 'G-1')

    def test_target_required(self):
        with self.assertRaises(ValidationError):
            self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'group', 'code': 'X'})
        with self.assertRaises(ValidationError):
            self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'partner', 'code': 'X'})

    def test_other_target_cleared(self):
        rec = self.Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'group',
                                'partner_group_id': self.group_a.id,
                                'partner_id': self.customer_fmcg.id, 'code': 'G-2'})
        self.assertFalse(rec.partner_id)

    def test_changes_logged_in_chatter(self):
        Code = self.Code.with_context(tracking_disable=False)
        rec = Code.create({'product_tmpl_id': self.tmpl.id, 'applies_to': 'partner',
                           'partner_id': self.customer_fmcg.id, 'code': 'P-1'})
        self._finish_tracking()  # tracking skips changes made in the same transaction step as create
        rec.code = 'P-2'
        rec.write({'applies_to': 'group', 'partner_group_id': self.group_a.id})
        self._finish_tracking()
        msgs = self.env['mail.message'].search([('model', '=', rec._name), ('res_id', '=', rec.id)])
        tracked = msgs.tracking_value_ids.mapped('field_id.name')
        self.assertIn('code', tracked)
        self.assertIn('applies_to', tracked)
        self.assertIn('partner_group_id', tracked)

    def _finish_tracking(self):
        self.env.flush_all()
        self.env.cr.precommit.run()
        self.env.flush_all()

    def test_group_without_applies_to_defaults_to_group(self):
        rec = self.Code.create({'product_tmpl_id': self.tmpl.id,
                                'partner_group_id': self.group_a.id, 'code': 'G-IMP'})
        self.assertEqual(rec.applies_to, 'group')
        rec2 = self.Code.create({'product_tmpl_id': self.tmpl.id,
                                 'partner_id': self.customer_fmcg.id, 'code': 'P-IMP'})
        self.assertEqual(rec2.applies_to, 'partner')

    def test_import_by_group_name_without_applies_to(self):
        result = self.Code.load(['product_tmpl_id', 'partner_group_id', 'code'],
                                [[self.tmpl.name, self.group_a.name, 'G-LOAD']])
        self.assertFalse(result['messages'], result['messages'])
        self.assertEqual(self.Code.search([('code', '=', 'G-LOAD')]).applies_to, 'group')
