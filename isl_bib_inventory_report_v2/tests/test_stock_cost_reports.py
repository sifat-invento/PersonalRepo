from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestStockCostReports(TransactionCase):
    """BRD Report List: Inventory Cost Summary, Item Costing, Locator Stock List and the Inventory menu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].create({'name': 'BRD Report WH', 'code': 'BRD'})
        cls.stock = cls.wh.lot_stock_id
        cls.shelf = cls.env['stock.location'].create({'name': 'Shelf A', 'location_id': cls.stock.id})
        cls.categ = cls.env['product.category'].create({'name': 'BRD Category'})
        cls.product = cls.env['product.product'].create({
            'name': 'BRD Product', 'default_code': 'BRD-001', 'barcode': 'BRD001BARCODE', 'is_storable': True,
            'standard_price': 10.0, 'categ_id': cls.categ.id})
        cls.lot_product = cls.env['product.product'].create({
            'name': 'BRD Lot Product', 'default_code': 'BRD-002', 'is_storable': True, 'tracking': 'lot',
            'standard_price': 5.0, 'categ_id': cls.categ.id})
        cls.lot_a = cls.env['stock.lot'].create({
            'name': 'LOT-A', 'product_id': cls.lot_product.id, 'isl_mfg_date': '2026-01-10'})
        cls.lot_b = cls.env['stock.lot'].create({'name': 'LOT-B', 'product_id': cls.lot_product.id})
        Quant = cls.env['stock.quant']
        Quant._update_available_quantity(cls.product, cls.stock, 7)
        Quant._update_available_quantity(cls.product, cls.shelf, 3)
        Quant._update_available_quantity(cls.lot_product, cls.shelf, 4, lot_id=cls.lot_a)
        Quant._update_available_quantity(cls.lot_product, cls.shelf, 6, lot_id=cls.lot_b)

    def _lines(self, xmlid):
        report = self.env.ref(xmlid)
        options = report.get_options({
            'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.product.id, self.lot_product.id],
            'unfold_all': True})
        labels = [column['expression_label'] for column in options['columns']]
        return [
            (line['level'], line['name'],
             {label: column.get('no_format') for label, column in zip(labels, line['columns'])})
            for line in report._get_lines(options)
        ]

    @staticmethod
    def _find(lines, name):
        return next(values for _level, line_name, values in lines if line_name == name)

    def test_inventory_cost_summary(self):
        lines = self._lines('isl_bib_inventory_report_v2.isl_stock_report_cost_summary')
        values = self._find(lines, self.product.display_name)
        self.assertEqual((values['qty'], values['unit_cost'], values['value']), (10.0, 10.0, 100.0))
        lot_values = self._find(lines, self.lot_product.display_name)
        self.assertEqual((lot_values['qty'], lot_values['value']), (10.0, 50.0))
        self.assertEqual(self._find(lines, 'Total')['value'], 150.0)

    def test_item_costing_groups_by_category(self):
        lines = self._lines('isl_bib_inventory_report_v2.isl_stock_report_item_costing')
        category = self._find(lines, self.categ.display_name)
        self.assertEqual((category['qty'], category['value']), (20.0, 150.0))
        product = self._find(lines, self.product.display_name)
        self.assertEqual((product['barcode'], product['unit_cost']), ('BRD001BARCODE', 10.0))

    def test_locator_stock_list(self):
        lines = self._lines('isl_bib_inventory_report_v2.isl_stock_report_locator')
        names = [name for _level, name, _values in lines]
        self.assertEqual(self._find(lines, self.shelf.display_name)['qty'], 13.0)
        self.assertEqual(self._find(lines, self.wh.display_name)['qty'], 20.0)
        lot_a = self._find(lines, 'LOT-A')
        self.assertEqual((lot_a['qty'], str(lot_a['mfg_date'])), (4.0, '2026-01-10'))
        self.assertEqual(self._find(lines, 'LOT-B')['qty'], 6.0)
        # an untracked product does not unfold into a "No Batch / Lot" line
        self.assertNotIn("No Batch / Lot", names)

    def test_cost_reports_lazy_lines_match_unfold_all(self):
        """Unfolding line by line gives the same lines as "unfold all" for the stock cost reports."""
        base = {'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.product.id, self.lot_product.id]}
        for key in ('cost_summary', 'item_costing', 'locator'):
            report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}')
            full = report._get_lines(report.get_options({**base, 'unfold_all': True}))
            options = report.get_options(base)
            lazy, todo = [], list(report._get_lines(options))
            while todo:
                line = todo.pop(0)
                lazy.append(line)
                if line.get('unfoldable') and line.get('expand_function'):
                    todo[0:0] = report._expand_unfoldable_line(
                        line['expand_function'], line['id'], None, options, None, 0, None)

            def shape(lines):
                return sorted((line['id'], line['name'], tuple(str(c.get('no_format')) for c in line['columns']))
                              for line in lines if not line['name'].startswith("Total "))
            self.assertEqual(shape(lazy), shape(full), key)

    def test_inventory_reporting_menus(self):
        """The custom inventory reports sit in Inventory > Reporting, without BRD numbers."""
        reporting = self.env.ref('stock.menu_warehouse_report')
        keys = ['stock_report_aging', 'stock_report_movement', 'stock_report_status', 'stock_report_dwell',
                'stock_report_cost_summary', 'stock_report_item_costing', 'stock_report_locator',
                'stock_report_register', 'stock_report_product_aging', 'product_list_by_category',
                'stock_report_warehouse_register', 'inventory_adjustment_history']
        for key in keys:
            menu = self.env.ref(f'isl_bib_inventory_report_v2.isl_menu_{key}')
            self.assertEqual(menu.parent_id, reporting, key)
            self.assertTrue(menu.action.exists(), key)
            self.assertFalse(menu.name[:2].isdigit(), menu.name)

    def test_products_list_by_category_lines(self):
        """Category > Product with barcode, type and UoM; no stock figures."""
        report = self.env.ref('isl_bib_inventory_report_v2.isl_stock_report_product_list')
        options = report.get_options({'isl_product_ids': [self.product.id, self.lot_product.id], 'unfold_all': True})
        labels = [column['expression_label'] for column in options['columns']]
        lines = [
            (line['level'], line['name'], {label: column.get('no_format') for label, column in zip(labels, line['columns'])})
            for line in report._get_lines(options)
        ]
        product = next(values for _level, name, values in lines if name == self.product.display_name)
        self.assertEqual((product['barcode'], product['uom']), ('BRD001BARCODE', self.product.uom_id.name))
        self.assertTrue(product['type'])
        self.assertEqual(self._find(lines, self.categ.display_name)['barcode'], '')


    def test_dated_reports_show_as_of_band(self):
        """Dated inventory reports head their columns with "As of <end date>", like the aging summary."""
        for key in ('movement', 'status', 'register', 'dwell'):
            report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}')
            options = report.get_options({})
            label = options['column_headers'][0][0]['name']
            self.assertTrue(label.startswith('As of '), (key, label))
            self.assertFalse(options['date']['string'].startswith('As of '), key)  # the date filter keeps its range

    def test_lots_serial_numbers_lines(self):
        """Product > lot: each lot line has its expiry, manufacturing date and quantity."""
        report = self.env.ref('isl_bib_inventory_report_v2.isl_stock_report_lot')
        options = report.get_options({'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.lot_product.id],
                                      'unfold_all': True})
        labels = [column['expression_label'] for column in options['columns']]
        lines = [
            (line['level'], line['name'], {label: column.get('no_format') for label, column in zip(labels, line['columns'])})
            for line in report._get_lines(options)
        ]
        product = self._find(lines, self.lot_product.display_name)
        self.assertEqual((product['qty'], product['uom']), (10.0, self.lot_product.uom_id.name))
        lot_a = self._find(lines, 'LOT-A')
        self.assertEqual((lot_a['qty'], str(lot_a['mfg_date'])), (4.0, '2026-01-10'))
        self.assertEqual(self._find(lines, 'LOT-B')['qty'], 6.0)


    def _report_lines(self, key, extra=None):
        report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}')
        options = report.get_options({'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.product.id],
                                      'unfold_all': True, **(extra or {})})
        labels = [column['expression_label'] for column in options['columns']]
        return options, [
            (line['level'], line['name'], {label: column.get('no_format') for label, column in zip(labels, line['columns'])})
            for line in report._get_lines(options)
        ]

    def test_stock_on_hand_per_location(self):
        _options, lines = self._report_lines('stock_on_hand')
        # warehouse > location > product: the product is listed under each location it is in
        product_qty = sorted(values['qty'] for _level, name, values in lines if name == self.product.display_name)
        self.assertEqual(product_qty, [3.0, 7.0])
        self.assertEqual(self._find(lines, self.shelf.display_name)['qty'], 3.0)  # the shelf, for this product only

    def test_valuation_cost_and_total(self):
        _options, lines = self._report_lines('valuation')
        product = self._find(lines, self.product.display_name)
        self.assertEqual((product['qty'], product['unit_cost'], product['value']), (10.0, 10.0, 100.0))

    def test_dated_reports_show_as_of_band_and_run(self):
        for key in ('stock_movement', 'adjustment'):
            options, lines = self._report_lines(key)
            self.assertTrue(options['column_headers'][0][0]['name'].startswith('As of '), key)
            self.assertIsInstance(lines, list)
