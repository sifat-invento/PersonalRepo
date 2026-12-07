from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestContacts(TransactionCase):
    """Customer / vendor master (Sales and Purchase BRD 5.1.2)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax = cls.env['account.tax'].search([('type_tax_use', '=', 'sale'), ('company_id', '=', cls.env.company.id)], limit=1)
        cls.group = cls.env['isl.partner.group'].create({
            'name': 'Test Holding', 'code': 'THOLD', 'street': 'Gulshan 1', 'city': 'Dhaka',
            'country_id': cls.env.ref('base.bd').id, 'bin': 'BIN-THOLD', 'sale_tax_id': cls.tax.id})

    def test_customer_requires_partner_group(self):
        with self.assertRaises(ValidationError):
            self.env['res.partner'].create({'name': 'No Group Customer', 'customer_rank': 1})

    def test_excel_import_needs_no_group(self):
        result = self.env['res.partner'].with_context(import_file=True).load(
            ['name', 'customer_rank'], [['Imported Customer', '1']])
        self.assertFalse(result['messages'])
        customer = self.env['res.partner'].browse(result['ids'])
        self.assertFalse(customer.isl_partner_group_id)
        self.assertRegex(customer.isl_customer_code, r'^C\d{6}$')

    def test_contact_person_needs_no_group(self):
        company = self.env['res.partner'].create({'name': 'Parent Co', 'customer_rank': 1, 'isl_partner_group_id': self.group.id})
        person = self.env['res.partner'].create({'name': 'Mr. Contact', 'parent_id': company.id})
        self.assertTrue(person)

    def test_clearing_partner_group_blocked(self):
        partner = self.env['res.partner'].create({'name': 'Grouped', 'customer_rank': 1, 'isl_partner_group_id': self.group.id})
        with self.assertRaises(ValidationError):
            partner.isl_partner_group_id = False

    def test_customer_and_vendor_codes(self):
        customer = self.env['res.partner'].create({'name': 'Cust', 'customer_rank': 1, 'isl_partner_group_id': self.group.id})
        vendor = self.env['res.partner'].create({'name': 'Vend', 'supplier_rank': 1})
        self.assertRegex(customer.isl_customer_code, r'^C\d{6}$')
        self.assertRegex(vendor.isl_vendor_code, r'^V\d{6}$')
        self.assertFalse(customer.isl_vendor_code)

    def test_vendor_needs_no_partner_group(self):
        vendor = self.env['res.partner'].create({'name': 'Vendor Only', 'supplier_rank': 1})
        self.assertFalse(vendor.isl_partner_group_id)

    def test_partner_is_customer_or_vendor_not_both(self):
        vendor = self.env['res.partner'].create({'name': 'Vend', 'supplier_rank': 1})
        with self.assertRaises(ValidationError):
            vendor.customer_rank = 1
        with self.assertRaises(UserError):
            vendor._increase_rank('customer_rank')
        customer = self.env['res.partner'].create({'name': 'Cust', 'customer_rank': 1, 'isl_partner_group_id': self.group.id})
        with self.assertRaises(UserError):
            customer._increase_rank('supplier_rank')

    def test_group_values_fill_new_customer(self):
        partner = self.env['res.partner'].create({'name': 'Filled', 'customer_rank': 1, 'isl_partner_group_id': self.group.id})
        self.assertEqual((partner.street, partner.city, partner.vat), ('Gulshan 1', 'Dhaka', 'BIN-THOLD'))
        self.assertEqual(partner.isl_sale_tax_id, self.tax)

    def test_given_values_are_kept_on_create(self):
        partner = self.env['res.partner'].create({
            'name': 'Own Address', 'customer_rank': 1, 'isl_partner_group_id': self.group.id, 'street': 'Banani 11'})
        self.assertEqual(partner.street, 'Banani 11')

    def test_group_onchange_on_form(self):
        form = Form(self.env['res.partner'])
        form.name = 'Form Customer'
        form.isl_partner_role = 'customer'
        form.isl_partner_group_id = self.group
        self.assertEqual(form.street, 'Gulshan 1')
        self.assertEqual(form.vat, 'BIN-THOLD')

    def test_state_sets_country_on_group(self):
        state = self.env['res.country.state'].search([('country_id', '=', self.env.ref('base.us').id)], limit=1)
        with Form(self.env['isl.partner.group']) as form:
            form.name = 'State Group'
            form.state_id = state
            self.assertEqual(form.country_id, state.country_id)

    def test_master_in_use_cannot_be_deleted(self):
        self.env['res.partner'].create({'name': 'User', 'customer_rank': 1, 'isl_partner_group_id': self.group.id})
        with self.assertRaises(UserError):
            self.group.unlink()

    def test_missing_master_fields(self):
        partner = self.env['res.partner'].create({'name': 'Bare', 'supplier_rank': 1, 'isl_partner_group_id': self.group.id,
                                                  'street': False, 'phone': False, 'email': False})
        self.assertEqual(len(partner._isl_missing_master_fields()), 2)

    def test_partner_type_on_contact_form(self):
        with Form(self.env['res.partner']) as form:
            form.name = 'Typed Partner'
            form.isl_partner_role = 'customer'
            form.isl_partner_group_id = self.group
            form.isl_customer_department_id = self.env['hr.department'].create({'name': 'Test Dept'})
            form.isl_customer_group_id = self.env['isl.customer.group'].create({'name': 'Test Retail'})
            form.property_payment_term_id = self.env.ref('account.account_payment_term_immediate')
            form.phone = '01700000000'
            form.email = 'typed@example.com'
        partner = form.record
        self.assertTrue(partner.customer_rank)
        self.assertFalse(partner.supplier_rank)
        self.assertRegex(partner.isl_customer_code, r'^C\d{6}$')
        partner.isl_partner_role = 'vendor'
        self.assertEqual((partner.customer_rank, bool(partner.supplier_rank)), (0, True))
        self.assertTrue(partner.isl_vendor_code)
        self.assertTrue(partner.isl_customer_code, "the code stays once given")

    def test_customer_type_needs_partner_group(self):
        with self.assertRaises(ValidationError):
            self.env['res.partner'].create({'name': 'Typed No Group', 'isl_partner_role': 'customer'})

    def test_menus_set_partner_type(self):
        self.assertEqual(Form(self.env['res.partner'].with_context(default_customer_rank=1)).isl_partner_role, 'customer')
        self.assertEqual(Form(self.env['res.partner'].with_context(default_supplier_rank=1)).isl_partner_role, 'vendor')

    def test_vendor_departments_import(self):
        sales = self.env['hr.department'].create({'name': 'Test Sales'})
        fmcg = self.env['hr.department'].create({'name': 'Test FMCG', 'parent_id': sales.id})
        it = self.env['hr.department'].create({'name': 'Test IT'})
        result = self.env['res.partner'].with_context(import_file=True).load(
            ['name', 'supplier_rank', 'isl_vendor_department_ids'],
            [['Imported Vendor', '1', 'Test Sales / Test FMCG,Test IT']])
        self.assertFalse(result['messages'])
        vendor = self.env['res.partner'].browse(result['ids'])
        self.assertEqual(vendor.isl_vendor_department_ids, fmcg | it)
        self.assertTrue(vendor.isl_vendor_code)

    def test_smoke_views_and_menus(self):
        for model in ('isl.partner.group', 'isl.customer.group', 'isl.company.type', 'isl.vendor.type'):
            self.env[model].get_view(view_type='list')
        self.env['res.partner'].get_view(self.env.ref('base.view_partner_form').id, 'form')
        self.assertTrue(self.env.ref('isl_bib_contacts.isl_partner_group_menu').action)
        menu = self.env.ref('isl_bib_contacts.isl_customer_department_menu')
        self.assertEqual(menu.action, self.env.ref('isl_bib_contacts.isl_department_action'))
        self.assertFalse(self.env.ref('isl_bib_contacts.isl_bib_department_menu', raise_if_not_found=False),
                         "only the Employees departments are offered as departments")
        self.assertNotIn('isl_bib_department_ids', self.env['res.partner']._fields, "vendors have no department")
