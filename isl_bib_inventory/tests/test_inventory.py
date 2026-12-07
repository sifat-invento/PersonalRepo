from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInventory(TransactionCase):
    """Product master, lots and returns (Inventory BRD)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(user=cls.env.ref('base.user_admin'))
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.partner = cls.env['res.partner'].create({'name': 'Test Partner'})

    def test_sku_unique_among_active_products(self):
        Product = self.env['product.product']
        first = Product.create({'name': 'A', 'default_code': 'T-SKU-1'})
        with self.assertRaises(ValidationError):
            Product.create({'name': 'B', 'default_code': 'T-SKU-1'})
        first.active = False
        self.assertTrue(Product.create({'name': 'C', 'default_code': 'T-SKU-1'}))

    def test_classification_in_use_cannot_be_deleted(self):
        value = self.env['isl.product.classification'].create({'name': 'T-Size', 'classification_type': 'size'})
        self.env['product.template'].create({'name': 'Sized', 'isl_size_id': value.id})
        with self.assertRaises(UserError):
            value.unlink()

    def test_import_classification_matches_its_type(self):
        """Excel import of a value existing under several types picks the one of the column's type."""
        Value = self.env['isl.product.classification']
        line = Value.create({'name': 'T-100 ML', 'classification_type': 'product_line'})
        size = Value.create({'name': 'T-100 ML', 'classification_type': 'size'})
        result = self.env['product.template'].with_context(import_file=True).load(
            ['name', 'isl_product_line_id', 'isl_size_id'], [['Imported', 'T-100 ML', 'T-100 ML']])
        self.assertFalse([m for m in result['messages'] if m['type'] == 'error'], result['messages'])
        self.assertFalse([m for m in result['messages'] if 'multiple matches' in m['message']], result['messages'])
        product = self.env['product.template'].browse(result['ids'])
        self.assertEqual(product.isl_product_line_id, line)
        self.assertEqual(product.isl_size_id, size)

        result = self.env['product.template'].with_context(
            import_file=True, name_create_enabled_fields={'isl_size_id': True}).load(
            ['name', 'isl_size_id'], [['Imported 2', 'T-200 ML']])
        self.assertEqual(self.env['product.template'].browse(result['ids']).isl_size_id.classification_type, 'size')

    def test_brand_sets_brand_group(self):
        group = self.env['isl.brand.group'].create({'name': 'T-Luxury'})
        brand = self.env['isl.brand'].create({'name': 'T-Brand', 'brand_group_id': group.id})
        with Form(self.env['product.template']) as form:
            form.name = 'Branded'
            form.isl_brand_id = brand
            self.assertEqual(form.isl_brand_group_id, group)

    def test_brand_group_in_use_cannot_be_deleted(self):
        group = self.env['isl.brand.group'].create({'name': 'T-Group'})
        self.env['isl.brand'].create({'name': 'T-Brand-2', 'brand_group_id': group.id})
        with self.assertRaises(UserError):
            group.unlink()

    def test_partner_sku_search(self):
        product = self.env['product.product'].create({'name': 'Penne', 'default_code': 'T-PEN'})
        self.env['isl.product.partner.code'].create({
            'product_tmpl_id': product.product_tmpl_id.id, 'partner_id': self.partner.id, 'code': 'PARTNER-PEN-1'})
        found = self.env['product.product'].with_context(partner_id=self.partner.id).name_search('PARTNER-PEN-1')
        self.assertIn(product.id, [r[0] for r in found])

    def test_mfg_date_required_at_receipt(self):
        product = self.env['product.product'].create({
            'name': 'Tracked', 'is_storable': True, 'tracking': 'lot', 'isl_use_mfg_date': True})
        receipt = self.env['stock.picking'].create({
            'picking_type_id': self.wh.in_type_id.id, 'partner_id': self.partner.id,
            'move_ids': [Command.create({'product_id': product.id, 'product_uom_qty': 5,
                                         'location_id': self.wh.in_type_id.default_location_src_id.id,
                                         'location_dest_id': self.wh.lot_stock_id.id})]})
        receipt.action_confirm()
        receipt.move_ids.move_line_ids.write({'lot_name': 'LOT-T1', 'quantity': 5})
        receipt.move_ids.picked = True
        with self.assertRaises(UserError):
            receipt.button_validate()
        receipt.move_ids.move_line_ids.isl_mfg_date = '2026-09-01'
        receipt.button_validate()
        self.assertEqual(str(receipt.move_ids.move_line_ids.lot_id.isl_mfg_date), '2026-09-01')

    def test_return_requires_reason(self):
        product = self.env['product.product'].create({'name': 'Returnable', 'is_storable': True})
        receipt = self.env['stock.picking'].create({
            'picking_type_id': self.wh.in_type_id.id, 'partner_id': self.partner.id,
            'move_ids': [Command.create({'product_id': product.id, 'product_uom_qty': 3,
                                         'location_id': self.wh.in_type_id.default_location_src_id.id,
                                         'location_dest_id': self.wh.lot_stock_id.id})]})
        receipt.action_confirm()
        receipt.move_ids.quantity = 3
        receipt.move_ids.picked = True
        receipt.button_validate()
        Return = self.env['stock.return.picking'].with_context(active_id=receipt.id, active_ids=receipt.ids, active_model='stock.picking')
        wizard = Return.create({})
        wizard.product_return_moves.quantity = 1
        with self.assertRaises(UserError):
            wizard.action_create_returns()
        wizard = Return.create({'isl_return_reason': 'Damaged'})
        wizard.product_return_moves.quantity = 1
        returned = self.env['stock.picking'].browse(wizard.action_create_returns()['res_id'])
        self.assertEqual(returned.isl_return_reason, 'Damaged')

    def test_transfer_lists_newest_first(self):
        arch = self.env['stock.picking'].get_view(self.env.ref('stock.vpicktree').id, 'list')['arch']
        self.assertIn('default_order="create_date desc"', arch)

    def test_smoke_views_and_menus(self):
        for model in ('isl.brand.group', 'isl.brand', 'isl.product.classification'):
            self.env[model].get_view(view_type='list')
        self.env['product.template'].get_view(self.env.ref('product.product_template_form_view').id, 'form')
        for xmlid in ('isl_bib_inventory.isl_menu_brand_group', 'isl_bib_inventory.isl_menu_brand',
                      'isl_bib_inventory.isl_menu_product_classification'):
            self.assertTrue(self.env.ref(xmlid).action)

    def test_partner_sku_import_applies_to_every_product_with_the_name(self):
        Template = self.env['product.template']
        twin_a = Template.create({'name': 'Twin Perfume 100ML'})
        twin_b = Template.create({'name': 'Twin Perfume 100ML'})
        single = Template.create({'name': 'Single Perfume 50ML'})
        Code = self.env['isl.product.partner.code']
        result = Code.load(['product_tmpl_id', 'partner_id', 'code'], [
            ['Twin Perfume 100ML', 'Test Partner', 'SKU-T'],
            ['Single Perfume 50ML', 'Test Partner', 'SKU-S'],
        ])
        self.assertFalse(result['messages'], result['messages'])
        self.assertEqual(Code.search([('code', '=', 'SKU-T')]).product_tmpl_id, twin_a | twin_b)
        self.assertEqual(Code.search([('code', '=', 'SKU-S')]).product_tmpl_id, single)

    def test_partner_sku_import_matches_internal_reference_and_barcode(self):
        Product = self.env['product.product']
        by_code = Product.create({'name': 'Coded Perfume', 'default_code': 'T-REF-77'})
        by_barcode = Product.create({'name': 'Barcoded Perfume', 'barcode': '8901234567890'})
        # codes that contain the imported values: a loose search finds two products, exact match must win
        Product.create({'name': 'Coded Perfume Mini', 'default_code': 'T-REF-770'})
        Product.create({'name': 'Barcoded Perfume Mini', 'barcode': '89012345678901'})
        Code = self.env['isl.product.partner.code']
        result = Code.load(['product_tmpl_id', 'partner_id', 'code'], [
            ['T-REF-77', 'Test Partner', 'SKU-REF'],
            ['8901234567890', 'Test Partner', 'SKU-BAR'],
        ])
        self.assertFalse(result['messages'], result['messages'])
        self.assertEqual(Code.search([('code', '=', 'SKU-REF')]).product_tmpl_id, by_code.product_tmpl_id)
        self.assertEqual(Code.search([('code', '=', 'SKU-BAR')]).product_tmpl_id, by_barcode.product_tmpl_id)

    def test_partner_sku_import_unknown_product_is_reported(self):
        Code = self.env['isl.product.partner.code']
        result = Code.load(['product_tmpl_id', 'partner_id', 'code'], [['No Such Product', 'Test Partner', 'X']])
        self.assertFalse(result['ids'])
        self.assertTrue(result['messages'])
        self.assertFalse(Code.search([('code', '=', 'X')]))
