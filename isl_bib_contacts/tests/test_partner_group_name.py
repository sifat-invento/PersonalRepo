from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPartnerGroupName(TransactionCase):
    """name is the plain Partner Group name; display_name adds the code; same name is allowed when codes differ."""

    def _group(self, name, code=False, **vals):
        return self.env['isl.partner.group'].create(dict({'name': name, 'code': code}, **vals))

    def test_display_name_with_code(self):
        group = self._group('Acme Holding', 'ACM')
        self.assertEqual(group.name, 'Acme Holding')
        self.assertEqual(group.display_name, '[ACM] Acme Holding')

    def test_display_name_without_code(self):
        group = self._group('Acme Holding')
        self.assertEqual(group.display_name, 'Acme Holding')

    def test_display_name_follows_changes(self):
        group = self._group('Acme Holding', 'ACM')
        group.code = False
        self.assertEqual(group.display_name, 'Acme Holding')
        group.write({'name': 'Acme Group', 'code': 'AG'})
        self.assertEqual(group.display_name, '[AG] Acme Group')

    def test_formatted_display_name_for_selector(self):
        # Selector dropdown: name, then the code in its own column (same as product selector)
        group = self._group('Acme Holding', 'ACM')
        formatted = group.with_context(formatted_display_name=True).display_name
        self.assertEqual(formatted, 'Acme Holding\t--ACM--')

    def test_name_is_mandatory(self):
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env['isl.partner.group'].create({'code': 'NONAME'})

    def test_search_by_code_in_selector(self):
        group = self._group('Searchable Holding', 'SRCH-1')
        found = self.env['isl.partner.group'].name_search('SRCH-1')
        self.assertIn(group.id, [record_id for record_id, _label in found])

    def test_import_resolves_exported_display_name(self):
        # Export writes "[code] name"; re-importing that text must find the same group (product-style [code] lookup)
        group = self._group('Acme Holding', 'ACM')
        other = self._group('Acme Holding', 'ACM2')
        found = self.env['isl.partner.group'].name_search(group.display_name, operator='=')
        self.assertEqual([g[0] for g in found], [group.id])
        found = self.env['isl.partner.group'].name_search(other.display_name, operator='=')
        self.assertEqual([g[0] for g in found], [other.id])

    def test_import_resolves_plain_code_and_name(self):
        group = self._group('Zed Unique Holding', 'ZUH')
        Group = self.env['isl.partner.group']
        self.assertEqual([g[0] for g in Group.name_search('ZUH', operator='=')], [group.id])
        self.assertEqual([g[0] for g in Group.name_search('Zed Unique Holding', operator='=')], [group.id])

    def test_import_unknown_bracket_code_finds_nothing(self):
        self._group('Acme Holding', 'ACM')
        self.assertFalse(self.env['isl.partner.group'].name_search('[NOPE] Acme Holding', operator='='))

    def test_customer_import_by_exported_group_text(self):
        group = self._group('Import Holding', 'IMP')
        self._group('Import Holding', 'IMP2')
        result = self.env['res.partner'].load(
            ['name', 'isl_partner_group_id'], [['Import Customer', group.display_name]])
        self.assertFalse(result['messages'], result['messages'])
        self.assertEqual(self.env['res.partner'].browse(result['ids']).isl_partner_group_id, group)

    def test_same_name_different_codes_allowed(self):
        first = self._group('Shared Name', 'S-1')
        second = self._group('Shared Name', 'S-2')
        self.assertEqual(first.display_name, '[S-1] Shared Name')
        self.assertEqual(second.display_name, '[S-2] Shared Name')

    def test_same_code_blocked(self):
        self._group('Code Owner', 'DUP')
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self._group('Another Name', 'DUP')

    def test_same_name_without_code_blocked(self):
        self._group('Plain Name')
        with self.assertRaises(ValidationError):
            self._group('Plain Name')

    def test_same_name_without_code_blocked_even_if_archived(self):
        self._group('Archived Plain').active = False
        with self.assertRaises(ValidationError):
            self._group('Archived Plain')

    def test_same_name_one_with_code_one_without_allowed(self):
        self._group('Mixed Name', 'MX')
        plain = self._group('Mixed Name')
        self.assertEqual(plain.display_name, 'Mixed Name')


@tagged('post_install', '-at_install')
class TestPartnerContactFieldsOptional(TransactionCase):
    """Email and phone are not mandatory on contacts; purchase still needs the address and contact person."""

    def test_customer_without_email_is_valid(self):
        group = self.env['isl.partner.group'].create({'name': 'No Mail Group', 'code': 'NMG'})
        partner = self.env['res.partner'].create({
            'name': 'No Mail Customer', 'customer_rank': 1, 'isl_partner_group_id': group.id, 'email': False})
        self.assertFalse(partner.email)

    def test_missing_master_fields_ignores_email(self):
        group = self.env['isl.partner.group'].create({'name': 'No Mail Vendor Group', 'code': 'NMV'})
        partner = self.env['res.partner'].create({
            'name': 'Vendor No Mail', 'supplier_rank': 1, 'isl_partner_group_id': group.id,
            'street': 'Road 1', 'phone': '+880100', 'email': False})
        self.assertNotIn('Email', partner._isl_missing_master_fields())

    def _field_attrs(self, xmlid, field_name):
        from lxml import etree
        view = self.env.ref(xmlid)
        arch = self.env['res.partner'].get_view(view.id, 'form')['arch']
        nodes = etree.fromstring(arch.encode()).xpath(f"//field[@name='{field_name}']")
        self.assertTrue(nodes, f"{field_name} not on {xmlid}")
        return [dict(node.attrib) for node in nodes]

    def test_phone_not_required_on_contact_form(self):
        for attrs in self._field_attrs('base.view_partner_form', 'phone'):
            self.assertNotEqual(attrs.get('required'), '1')
            self.assertNotIn('isl_partner_role', attrs.get('required', ''))

    def test_partner_group_rejects_purchase_tax(self):
        purchase_tax = self.env['account.tax'].search([('type_tax_use', '=', 'purchase')], limit=1)
        self.assertTrue(purchase_tax)
        with self.assertRaises(ValidationError):
            self.env['isl.partner.group'].create({'name': 'Wrong Tax Group', 'code': 'WTG', 'sale_tax_id': purchase_tax.id})

    def test_partner_group_accepts_sale_tax_via_write(self):
        sale_tax = self.env['account.tax'].search([('type_tax_use', '=', 'sale')], limit=1)
        group = self.env['isl.partner.group'].create({'name': 'Sale Tax Group', 'code': 'STG'})
        group.sale_tax_id = sale_tax
        self.assertEqual(group.sale_tax_id, sale_tax)

    def test_email_not_required_on_quick_create_popup(self):
        for attrs in self._field_attrs('base.view_partner_simple_form', 'email'):
            self.assertNotIn(attrs.get('required'), ('True', '1', 'true'))
