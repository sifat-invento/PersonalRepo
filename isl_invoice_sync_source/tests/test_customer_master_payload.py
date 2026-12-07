from odoo.tests import tagged

from .common import SyncExportCommon

PAYLOAD_CONTACT_KEYS = {'ref', 'name', 'type', 'function', 'email', 'phone', 'is_company', 'street', 'street2',
                        'city', 'zip', 'state', 'country'}


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPayloadCustomerMaster(SyncExportCommon):
    """Company or person, the address and the active child contacts travel with every invoice."""

    def setUp(self):
        super().setUp()
        self.dhaka = self.env['res.country.state'].search([('code', '=', 'BD-C')], limit=1)
        self.bd = self.env.ref('base.bd')
        self.company = self._make_customer(
            'Master Company', is_company=True, street='House 1, Road 2', street2='Block B', city='Dhaka',
            zip='1212', state_id=self.dhaka.id, country_id=self.bd.id)

    def _payload(self, move):
        return self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])._sync_push_payload()

    def test_company_address_type_and_state_code_are_sent(self):
        payload = self._payload(self._post_invoice(partner=self.company))
        self.assertIs(payload['customer_is_company'], True)
        self.assertEqual(payload['customer_street'], 'House 1, Road 2')
        self.assertEqual(payload['customer_street2'], 'Block B')
        self.assertEqual(payload['customer_city'], 'Dhaka')
        self.assertEqual(payload['customer_zip'], '1212')
        self.assertEqual(payload['customer_state'], 'BD-C')
        self.assertEqual(payload['customer_country'], 'BD')

    def test_person_customer_sends_is_company_false(self):
        person = self._make_customer('Master Person', is_company=False)
        self.assertIs(self._payload(self._post_invoice(partner=person))['customer_is_company'], False)

    def test_empty_address_is_sent_as_false(self):
        # A Partner Group without an address: the customer's address comes only from the group when it has one
        blank_group = self.env['isl.partner.group'].create({'name': 'Master Blank Group', 'code': 'MBG'})
        bare = self._make_customer('Master Bare', is_company=True, isl_partner_group_id=blank_group.id)
        payload = self._payload(self._post_invoice(partner=bare))
        for key in ('customer_street', 'customer_street2', 'customer_city', 'customer_zip', 'customer_state',
                    'customer_country'):
            with self.subTest(key=key):
                self.assertIs(payload[key], False)

    def test_active_contacts_are_sent_with_their_keys(self):
        child = self.env['res.partner'].create({
            'name': 'Accounts Person', 'parent_id': self.company.id, 'type': 'contact', 'function': 'Accountant',
            'email': 'accounts@example.com', 'phone': '+8801711000002'})
        payload = self._payload(self._post_invoice(partner=self.company))
        self.assertEqual(len(payload['customer_contacts']), 1)
        contact = payload['customer_contacts'][0]
        self.assertEqual(set(contact), PAYLOAD_CONTACT_KEYS)
        self.assertEqual(contact['ref'], str(child.id))
        self.assertEqual(contact['name'], 'Accounts Person')
        self.assertEqual(contact['function'], 'Accountant')
        self.assertEqual(contact['email'], 'accounts@example.com')
        self.assertEqual(contact['type'], 'contact')

    def test_archived_contacts_are_not_sent(self):
        self.env['res.partner'].create({'name': 'Old Person', 'parent_id': self.company.id, 'active': False})
        payload = self._payload(self._post_invoice(partner=self.company))
        self.assertEqual(payload['customer_contacts'], [])

    def test_invoice_to_a_contact_person_sends_the_company_address(self):
        person = self.env['res.partner'].create({'name': 'Invoice Person', 'parent_id': self.company.id,
                                                 'type': 'invoice'})
        payload = self._payload(self._post_invoice(partner=person))
        self.assertEqual(payload['customer_name'], 'Master Company')
        self.assertEqual(payload['customer_street'], 'House 1, Road 2')
        self.assertTrue(payload['customer_is_company'])
