from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPartnerGroupFlags(TransactionCase):
    """Track Bill Submission / Track Blocked live on the Partner Group and reach the customer automatically."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bd = cls.env.ref('base.bd')
        cls.billing = cls.env['isl.partner.group'].create({
            'name': 'Flag Billing Group', 'code': 'FLG-B', 'country_id': cls.bd.id, 'track_bill_submission': True})
        cls.blocking = cls.env['isl.partner.group'].create({
            'name': 'Flag Blocking Group', 'code': 'FLG-K', 'country_id': cls.bd.id, 'track_blocked': True})
        cls.plain = cls.env['isl.partner.group'].create({
            'name': 'Flag Plain Group', 'code': 'FLG-P', 'country_id': cls.bd.id})

    def _customer(self, group, **vals):
        return self.env['res.partner'].create(dict({
            'name': 'Flag Customer', 'is_company': True, 'customer_rank': 1,
            'isl_partner_group_id': group.id}, **vals))

    def test_customer_takes_the_group_flags_on_create(self):
        customer = self._customer(self.billing)
        self.assertTrue(customer.isl_track_bill_submission)
        self.assertFalse(customer.isl_track_blocked)

    def test_blocking_group_flag_reaches_the_customer(self):
        customer = self._customer(self.blocking)
        self.assertFalse(customer.isl_track_bill_submission)
        self.assertTrue(customer.isl_track_blocked)

    def test_plain_group_gives_no_flags(self):
        customer = self._customer(self.plain)
        self.assertFalse(customer.isl_track_bill_submission)
        self.assertFalse(customer.isl_track_blocked)

    def test_changing_the_group_moves_the_flags(self):
        customer = self._customer(self.billing)
        customer.write({'isl_partner_group_id': self.blocking.id})
        self.assertFalse(customer.isl_track_bill_submission)
        self.assertTrue(customer.isl_track_blocked)

    def test_changing_the_group_flags_updates_its_customers(self):
        customer = self._customer(self.plain)
        self.plain.write({'track_bill_submission': True})
        self.assertTrue(customer.isl_track_bill_submission)

    def test_group_refuses_both_flags(self):
        with self.assertRaises(ValidationError):
            self.env['isl.partner.group'].create({
                'name': 'Flag Both Group', 'code': 'FLG-X', 'country_id': self.bd.id,
                'track_bill_submission': True, 'track_blocked': True})

    def test_customer_refuses_both_flags(self):
        with self.assertRaises(ValidationError):
            self._customer(self.plain, isl_track_bill_submission=True, isl_track_blocked=True)
