from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


class InventoryReportCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].create({'name': 'Report WH', 'code': 'RPT'})
        cls.stock = cls.wh.lot_stock_id
        Location = cls.env['stock.location']
        cls.dispatch = Location.create({'name': 'Dispatch', 'location_id': cls.stock.id, 'isl_stock_use': 'staging'})
        cls.qc_failed = Location.create({'name': 'QC Failed', 'location_id': cls.stock.id, 'isl_stock_use': 'unusable'})
        cls.supplier = cls.env.ref('stock.stock_location_suppliers')
        cls.customer = cls.env.ref('stock.stock_location_customers')
        cls.product = cls.env['product.product'].create({
            'name': 'Report Product', 'default_code': 'RPT-001', 'is_storable': True, 'standard_price': 10.0})

    def _move(self, src, dst, qty, done=True):
        move = self.env['stock.move'].create({
            'product_id': self.product.id, 'product_uom_qty': qty, 'product_uom': self.product.uom_id.id,
            'location_id': src.id, 'location_dest_id': dst.id})
        move._action_confirm()
        move._action_assign()
        if done:
            move.quantity = qty
            move.picked = True
            move._action_done()
        return move

    def _flows(self):
        self._move(self.supplier, self.stock, 10)
        self._move(self.stock, self.dispatch, 3)
        self._move(self.stock, self.qc_failed, 2)
        self._move(self.stock, self.customer, 1)
        self._move(self.stock, self.customer, 2, done=False)  # reserved

    def _backdate(self, move, days):
        move.move_line_ids.date = fields.Datetime.now() - timedelta(days=days)

    def _lines(self, key, **extra_options):
        """Report lines as (level, name, {column label: raw value})."""
        report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}')
        options = report.get_options({
            'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.product.id], 'unfold_all': True,
            **extra_options})
        labels = [column['expression_label'] for column in options['columns']]
        return [
            (line['level'], line['name'],
             {label: column.get('no_format') for label, column in zip(labels, line['columns'])})
            for line in report._get_lines(options)
        ]

    def _line(self, key, name):
        return next(values for _level, line_name, values in self._lines(key) if line_name == name)


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInventoryReports(InventoryReportCommon):
    """Inventory BRD 5.14 custom reports."""

    def test_warehouse_register(self):
        self._flows()
        values = self._line('warehouse_register', self.product.display_name)
        self.assertEqual(
            [values[k] for k in ('on_hand', 'reserved', 'staging', 'unusable', 'available')], [9, 2, 3, 2, 2])

    def test_product_movement_skips_internal_transfers(self):
        self._flows()
        lines = self._lines('movement')
        product = self._line('movement', self.product.display_name)
        self.assertEqual([product[k] for k in ('opening', 'qty_in', 'qty_out', 'closing')], [0, 10, 1, 9])
        moves = [values for level, _name, values in lines if level == 3]
        self.assertEqual([m['qty_in'] for m in moves], [10, 0])
        self.assertEqual([m['closing'] for m in moves], [10, 9])
        self.assertEqual(lines[-1][1], "Total")

    def test_product_register_cumulative(self):
        self._flows()
        lines = self._lines('register')
        stock_index = next(i for i, (level, name, _v) in enumerate(lines) if level == 2 and name == self.stock.display_name)
        product = lines[stock_index + 1][2]
        self.assertEqual([product[k] for k in ('opening', 'qty_in', 'qty_out', 'closing')], [0, 10, 6, 4])
        last_move = lines[stock_index + 5][2]
        self.assertEqual([last_move[k] for k in ('cum_in', 'cum_out', 'closing')], [10, 6, 4])

    def test_product_stock_status(self):
        self._flows()
        lines = self._lines('status')
        stock_index = next(i for i, (level, name, _v) in enumerate(lines) if level == 2 and name == self.stock.display_name)
        product = lines[stock_index + 1][2]
        self.assertEqual([product[k] for k in ('opening', 'qty_in', 'qty_out', 'closing', 'value')], [0, 10, 6, 4, 40])
        total = lines[-1][2]
        self.assertEqual((total['closing'], total['value']), (9, 90))

    def test_inventory_aging(self):
        self._flows()
        total = self._lines('aging')[-1][2]
        self.assertEqual((total['on_hand'], total['age_30'], total['value']), (9, 9, 90))

    def test_products_aging_first_in_first_out(self):
        self._flows()
        self._move(self.supplier, self.stock, 5)
        lines = self._lines('product_aging')
        receipts = [values for level, _name, values in lines if level == 3]
        self.assertEqual([r['qty_in'] for r in receipts], [10, 5])
        self.assertEqual([r['qty_out'] for r in receipts], [1, 0])
        self.assertEqual([r['balance'] for r in receipts], [9, 5])
        self.assertEqual([r['days'] for r in receipts], [0, 0])

    def test_dwell_time_stays(self):
        self._move(self.supplier, self.stock, 5)
        self._move(self.stock, self.customer, 5)
        self._move(self.supplier, self.stock, 4)
        stays = [values for level, _name, values in self._lines('dwell') if level == 3]
        self.assertEqual(len(stays), 2)
        self.assertTrue(stays[0]['exit_date'])
        self.assertEqual((stays[0]['days'], stays[0]['days_outside']), (0, 0))
        self.assertFalse(stays[1]['exit_date'])

    def test_inventory_aging_new_receipt_keeps_its_own_age(self):
        """Odoo gives the quant the oldest date of its stock; the aging must still split old and new stock."""
        self._backdate(self._move(self.supplier, self.stock, 10), 400)
        self._move(self.stock, self.customer, 4)
        quant = self.env['stock.quant'].search([('product_id', '=', self.product.id), ('location_id', '=', self.stock.id)])
        quant.in_date = fields.Datetime.now() - timedelta(days=400)
        self._move(self.supplier, self.stock, 5)
        self.assertEqual(quant.in_date.date(), (fields.Datetime.now() - timedelta(days=400)).date())
        values = self._line('aging', self.product.display_name)
        self.assertEqual((values['on_hand'], values['age_over'], values['age_30']), (11, 6, 5))
        self.assertEqual(values['uom'], self.product.uom_id.name)

    def test_dwell_open_stay_counted_to_period_end(self):
        self._backdate(self._move(self.supplier, self.stock, 5), 60)
        today = fields.Date.context_today(self.env['res.users'])
        period = {'date_from': fields.Date.to_string(today - timedelta(days=90)),
                  'date_to': fields.Date.to_string(today - timedelta(days=30)),
                  'filter': 'custom', 'mode': 'range'}
        stays = [values for level, _name, values in self._lines('dwell', date=period) if level == 3]
        self.assertEqual(len(stays), 1)
        self.assertFalse(stays[0]['exit_date'])
        self.assertEqual(stays[0]['days'], 30)

    def test_report_opens_with_first_level_only(self):
        """Lines under a warehouse are built when it is unfolded, so the report opens fast."""
        self._flows()
        report = self.env.ref('isl_bib_inventory_report_v2.isl_stock_report_movement')
        options = report.get_options({'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.product.id]})
        def without_section_totals(lines):  # "Total <line>" lines added by the company's totals below sections
            return [line for line in lines if not line['name'].startswith("Total ")]

        lines = without_section_totals(report._get_lines(options))
        self.assertEqual([(line['level'], line['name']) for line in lines], [(1, self.wh.display_name), (1, "Total")])
        warehouse_line = lines[0]
        self.assertEqual(warehouse_line['expand_function'], '_report_expand_unfoldable_line_isl_tree')
        children = without_section_totals(report._expand_unfoldable_line(
            warehouse_line['expand_function'], warehouse_line['id'], None, options, None, 0, None))
        self.assertEqual([(line['level'], line['name']) for line in children], [(2, self.product.display_name)])
        documents = report._expand_unfoldable_line(
            children[0]['expand_function'], children[0]['id'], None, options, None, 0, None)
        self.assertEqual([line['level'] for line in documents], [3, 3])

    def test_stock_user_can_open_reports(self):
        self._flows()
        user = self.env['res.users'].create({
            'name': 'Stock Only', 'login': 'isl_stock_only',
            'group_ids': [(6, 0, [self.env.ref('stock.group_stock_user').id])]})
        for key in ('aging', 'movement', 'register', 'status', 'product_aging', 'warehouse_register', 'dwell'):
            report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}').with_user(user)
            options = report.get_options({'unfold_all': True})
            self.assertTrue(report.get_report_information(options)['lines'])

    def test_smoke_report_menus(self):
        for key in ('aging', 'movement', 'register', 'status', 'product_aging', 'warehouse_register', 'dwell'):
            menu = self.env.ref(f'isl_bib_inventory_report_v2.isl_menu_stock_report_{key}')
            self.assertEqual(menu.action.tag, 'account_report')
            report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}')
            self.assertEqual(menu.action.context, "{'report_id': %s}" % report.id)

    def test_excel_and_pdf_export(self):
        self._flows()
        report = self.env.ref('isl_bib_inventory_report_v2.isl_stock_report_status')
        options = report.get_options({'unfold_all': True})
        self.assertTrue(report.export_to_xlsx(options)['file_content'])

    def test_lazy_lines_match_unfold_all(self):
        """Unfolding line by line (one scoped query per line) gives the same lines as "unfold all"."""
        self._flows()
        self._move(self.supplier, self.stock, 5)
        for key in ('aging', 'movement', 'register', 'status', 'product_aging', 'warehouse_register', 'dwell'):
            report = self.env.ref(f'isl_bib_inventory_report_v2.isl_stock_report_{key}')
            base = {'isl_warehouse_ids': [self.wh.id], 'isl_product_ids': [self.product.id]}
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
                return sorted((line['id'], line['level'], line['name'],
                               tuple(column.get('no_format') for column in line['columns']))
                              for line in lines if not line['name'].startswith("Total "))  # section totals
            self.assertEqual(shape(lazy), shape(full), key)
