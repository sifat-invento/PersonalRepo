import base64
import io

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

try:
    import openpyxl
except ImportError:
    openpyxl = None


@tagged('post_install', '-at_install')
class TestLotUpload(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.shelf = cls.env['stock.location'].create(
            {'name': 'Shelf 1', 'location_id': cls.stock.id})
        cls.product = cls.env['product.product'].create({
            'name': 'Tyre 1000-20', 'type': 'consu', 'is_storable': True,
            'tracking': 'lot', 'sale_ok': True,
        })
        cls.lots = {}
        for name, qty, location in (('LOT-A', 10, cls.stock), ('LOT-B', 5, cls.shelf),
                                    ('LOT-C', 3, cls.stock)):
            lot = cls.env['stock.lot'].create({'name': name, 'product_id': cls.product.id})
            cls.env['stock.quant']._update_available_quantity(
                cls.product, location, qty, lot_id=lot)
            cls.lots[name] = lot
        cls.customer = cls.env['res.partner'].create({'name': 'Customer'})

    def _delivery(self, demand=12, confirm=True):
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.out_type_id.id,
            'partner_id': self.customer.id,
            'location_id': self.stock.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            'move_ids': [(0, 0, {
                'product_id': self.product.id,
                'product_uom_qty': demand,
                'location_id': self.stock.id,
                'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            })],
        })
        if confirm:
            picking.action_confirm()
            picking.action_assign()
        return picking

    def _upload(self, picking, rows, file_name='lots.csv'):
        content = '\n'.join(','.join(str(c) for c in row) for row in rows).encode()
        return self.env['isl.lot.upload'].create({
            'picking_id': picking.id,
            'move_id': picking.move_ids.id,
            'file': base64.b64encode(content),
            'file_name': file_name,
        })

    def test_preview_rejections(self):
        picking = self._delivery(demand=12)
        upload = self._upload(picking, [
            ('Lot', 'Qty'),
            ('LOT-A', 8),
            ('LOT-B', 6),     # only 5 in stock
            ('LOT-A', 1),     # repeated
            ('LOT-X', 1),     # unknown lot
            ('', 2),          # no lot
            ('LOT-C', 'abc'),  # bad qty
            ('LOT-C', 3),
            ('LOT-B', 2),     # repeated as well
        ])
        upload.action_preview()
        self.assertEqual(upload.state, 'preview')
        self.assertEqual(upload.total_count, 8)
        self.assertEqual(upload.success_count, 2)
        self.assertEqual(upload.rejected_count, 6)
        self.assertEqual(upload.valid_line_ids.mapped('lot_name'), ['LOT-A', 'LOT-C'])
        reasons = upload.rejected_line_ids.mapped('reason')
        self.assertTrue(any('is free in' in r for r in reasons))
        self.assertTrue(any('repeated' in r for r in reasons))
        self.assertTrue(any('does not exist' in r for r in reasons))
        self.assertTrue(any('missing' in r for r in reasons))
        self.assertTrue(any('not a positive number' in r for r in reasons))
        # Nothing is touched on the delivery until the upload is confirmed.
        self.assertFalse(picking.move_line_ids.filtered(lambda ml: ml.lot_id == self.lots['LOT-C']))

    def test_demand_cannot_be_exceeded(self):
        picking = self._delivery(demand=12)
        upload = self._upload(picking, [('Lot', 'Qty'), ('LOT-A', 10), ('LOT-B', 5)])
        upload.action_preview()
        rejected = upload.rejected_line_ids
        self.assertEqual(rejected.lot_name, 'LOT-B')
        self.assertIn('Exceeds the demand', rejected.reason)

    def test_confirm_applies_valid_rows(self):
        picking = self._delivery(demand=12)
        self.assertEqual(picking.state, 'assigned')
        upload = self._upload(picking, [('Lot', 'Qty'), ('LOT-B', 4), ('LOT-C', 3), ('LOT-X', 1)])
        upload.action_preview()
        upload.action_confirm()
        self.assertEqual(upload.state, 'done')
        lines = picking.move_line_ids
        self.assertEqual(sorted(lines.mapped('lot_id.name')), ['LOT-B', 'LOT-C'])
        self.assertEqual(sum(lines.mapped('quantity')), 7)
        # LOT-B is taken from the shelf it actually sits on.
        self.assertEqual(lines.filtered(lambda ml: ml.lot_id.name == 'LOT-B').location_id, self.shelf)
        self.assertEqual(picking.lot_upload_count, 1)
        self.assertTrue(picking.message_ids.filtered(lambda m: upload.name in (m.body or '')))

    def test_draft_transfer_blocked(self):
        picking = self._delivery(demand=5, confirm=False)
        self.assertEqual(picking.state, 'draft')
        self.assertFalse(picking.can_upload_lots)
        self.assertFalse(picking.move_ids.can_import_lots)
        with self.assertRaises(UserError):
            picking.action_upload_lots()
        with self.assertRaises(UserError):
            picking.move_ids.action_open_lot_import()
        upload = self._upload(picking, [('Lot', 'Qty'), ('LOT-C', 3)])
        with self.assertRaises(UserError):
            upload.action_preview()
        picking.action_confirm()
        self.assertTrue(picking.can_upload_lots)
        self.assertTrue(picking.move_ids.can_import_lots)

    def test_waiting_delivery_and_xlsx(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        picking = self._delivery(demand=5, confirm=False)
        picking.action_confirm()
        self.assertIn(picking.state, ('confirmed', 'assigned'))
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(['Lot Number', 'Quantity'])
        sheet.append(['LOT-C', 3])
        sheet.append(['LOT-A', 2])
        buffer = io.BytesIO()
        workbook.save(buffer)
        upload = self.env['isl.lot.upload'].create({
            'picking_id': picking.id, 'move_id': picking.move_ids.id,
            'file': base64.b64encode(buffer.getvalue()), 'file_name': 'lots.xlsx',
        })
        upload.action_preview()
        self.assertEqual(upload.success_count, 2)
        upload.action_confirm()
        self.assertEqual(picking.state, 'assigned')
        self.assertEqual(sum(picking.move_line_ids.mapped('quantity')), 5)

    def test_reupload_replaces_own_lots(self):
        picking = self._delivery(demand=10)
        first = self._upload(picking, [('Lot', 'Qty'), ('LOT-A', 10)])
        first.action_preview()
        first.action_confirm()
        # The line's own reservation of LOT-A counts as free for its next upload.
        second = self._upload(picking, [('Lot', 'Qty'), ('LOT-A', 7), ('LOT-C', 3)])
        second.action_preview()
        self.assertEqual(second.rejected_count, 0)
        second.action_confirm()
        self.assertEqual(sum(picking.move_line_ids.mapped('quantity')), 10)
        self.assertEqual(sorted(picking.move_line_ids.mapped('lot_id.name')), ['LOT-A', 'LOT-C'])

    def test_blocked_states_and_products(self):
        picking = self._delivery(demand=3)
        picking.move_ids.quantity = 3
        picking.move_ids.picked = True
        picking.button_validate()
        upload = self._upload(picking, [('Lot', 'Qty'), ('LOT-C', 1)])
        with self.assertRaises(UserError):
            upload.action_preview()

        untracked = self.env['product.product'].create(
            {'name': 'Untracked', 'type': 'consu', 'is_storable': True, 'sale_ok': True})
        other = self._delivery(demand=1)
        other.move_ids.product_id = untracked
        self.assertFalse(other.can_upload_lots)
        with self.assertRaises(UserError):
            other.action_upload_lots()

    def test_all_rejected_cannot_confirm(self):
        picking = self._delivery(demand=2)
        upload = self._upload(picking, [('Lot', 'Qty'), ('LOT-X', 1)])
        upload.action_preview()
        with self.assertRaises(UserError):
            upload.action_confirm()

    def _receipt(self, demand=10):
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': self.stock.id,
            'move_ids': [(0, 0, {
                'product_id': self.product.id,
                'product_uom_qty': demand,
                'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': self.stock.id,
            })],
        })
        picking.action_confirm()
        return picking

    def test_receipt_creates_new_lots(self):
        picking = self._receipt(demand=10)
        upload = self._upload(picking, [('Lot', 'Qty'), ('NEW-1', 6), ('LOT-A', 3), ('NEW-2', 2)])
        upload.action_preview()
        # New lots are fine on a receipt; the demand still caps the total.
        self.assertEqual(upload.valid_line_ids.mapped('lot_name'), ['NEW-1', 'LOT-A'])
        self.assertIn('Exceeds the demand', upload.rejected_line_ids.reason)
        upload.action_confirm()
        lines = picking.move_line_ids
        self.assertEqual(sorted(self._names(lines)), ['LOT-A', 'NEW-1'])
        self.assertEqual(lines.filtered(lambda ml: ml.lot_name == 'NEW-1').quantity, 6)
        self.assertEqual(lines.filtered(lambda ml: ml.lot_id == self.lots['LOT-A']).quantity, 3)
        # 9 of 10 received: validate without a backorder.
        res = picking.button_validate()
        self.env[res['res_model']].with_context(res['context']).create({}).process_cancel_backorder()
        self.assertEqual(picking.state, 'done')
        self.assertTrue(self.env['stock.lot'].search(
            [('name', '=', 'NEW-1'), ('product_id', '=', self.product.id)]))

    @staticmethod
    def _names(move_lines):
        return [ml.lot_id.name or ml.lot_name for ml in move_lines]

    def test_update_mode_keeps_other_lots(self):
        picking = self._receipt(demand=10)
        first = self._upload(picking, [('Lot', 'Qty'), ('NEW-1', 4), ('NEW-2', 3)])
        first.action_preview()
        first.action_confirm()
        second = self._upload(picking, [('Lot', 'Qty'), ('NEW-2', 5), ('NEW-3', 2)])
        second.mode = 'update'
        second.action_preview()
        # NEW-1 (4) stays, NEW-2 goes 3 -> 5, NEW-3 adds 2: 11 is over the demand of 10.
        self.assertEqual(second.valid_line_ids.mapped('lot_name'), ['NEW-2'])
        self.assertEqual(second.rejected_line_ids.lot_name, 'NEW-3')
        second.action_confirm()
        lines = picking.move_line_ids
        self.assertEqual(sorted(self._names(lines)), ['NEW-1', 'NEW-2'])
        self.assertEqual(sum(lines.mapped('quantity')), 9)

    def test_dialog_from_detailed_operations(self):
        picking = self._delivery(demand=5)
        move = picking.move_ids
        self.assertTrue(move.can_import_lots)
        action = move.action_open_lot_import()
        self.assertEqual(action['target'], 'new')
        upload = self.env['isl.lot.upload'].browse(action['res_id'])
        self.assertEqual(upload.move_id, move)
        upload.write({'file': base64.b64encode(b'Lot,Qty\nLOT-C,3\nLOT-A,\nLOT-A,2\n'),
                      'file_name': 'lots.csv'})
        action = upload.action_dialog_preview()
        self.assertEqual(action['res_id'], upload.id)
        # The blank-qty row is skipped, not rejected.
        self.assertEqual((upload.total_count, upload.success_count), (2, 2))
        # Import keeps the wizard open on the result; Close goes back to the line.
        action = upload.action_dialog_confirm()
        self.assertEqual((action['res_id'], upload.state), (upload.id, 'done'))
        self.assertEqual(sum(move.move_line_ids.mapped('quantity')), 5)
        self.assertEqual(upload.action_dialog_close()['res_id'], move.id)

    def _template_rows(self, upload):
        action = upload.action_download_template()
        attachment = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        sheet = openpyxl.load_workbook(io.BytesIO(base64.b64decode(attachment.datas))).active
        return [row for row in sheet.iter_rows(values_only=True)]

    def _template_blocks(self, rows):
        """{product code: (product row, lot header row, lot rows)} of the template."""
        starts = [i for i in range(len(rows) - 1) if rows[i + 1][1] == 'Lot']
        blocks = {}
        for n, start in enumerate(starts):
            end = starts[n + 1] - 1 if n + 1 < len(starts) else len(rows)  # a blank row between products
            blocks[rows[start][0]] = (rows[start], rows[start + 1], rows[start + 2:end])
        return blocks

    def _filled_template(self, upload, fill):
        """The template of `upload` with `fill(sheet)` applied, set as the upload file."""
        action = upload.action_download_template()
        attachment = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        workbook = openpyxl.load_workbook(io.BytesIO(base64.b64decode(attachment.datas)))
        fill(workbook.active)
        buffer = io.BytesIO()
        workbook.save(buffer)
        upload.write({'file': base64.b64encode(buffer.getvalue()), 'file_name': 'filled.xlsx'})

    def test_template_lists_free_lots(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        picking = self._delivery(demand=1)
        upload = self.env['isl.lot.upload'].create(
            {'picking_id': picking.id, 'move_id': picking.move_ids.id})
        rows = self._template_rows(upload)
        self.assertEqual(rows[0][:5], ('Product Code', 'Product', 'UoM', 'Demand', 'Total Qty'))
        product_row, lot_header, lots = self._template_blocks(rows)[None]
        self.assertEqual(product_row[1:5], (self.product.name, self.product.uom_id.name, 1, '=SUM(D4:D6)'))
        self.assertEqual(lot_header[1:6], ('Lot', 'Free Qty', 'Qty', 'Manufacturing Date', 'Expiry Date'))
        self.assertEqual({row[1]: row[2] for row in lots}, {'LOT-A': 10, 'LOT-B': 5, 'LOT-C': 3})
        self.assertTrue(all(row[3] is None for row in lots))

    def test_filled_template_uploads(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        picking = self._delivery(demand=4)
        upload = self.env['isl.lot.upload'].create(
            {'picking_id': picking.id, 'move_id': picking.move_ids.id})

        def fill(sheet):
            for row in sheet.iter_rows(min_row=2):
                if row[1].value == 'LOT-C':
                    row[3].value = 3
        self._filled_template(upload, fill)
        upload.action_preview()
        self.assertEqual(upload.valid_line_ids.mapped('lot_name'), ['LOT-C'])
        self.assertFalse(upload.rejected_line_ids)

    # ------------------------------------------------------------ several products
    def _multi_receipt(self):
        other = self.env['product.product'].create({
            'name': 'Tube 1000-20', 'default_code': 'TUB-1', 'type': 'consu',
            'is_storable': True, 'tracking': 'lot', 'sale_ok': True,
        })
        untracked = self.env['product.product'].create({
            'name': 'Flap', 'default_code': 'FLP-1', 'type': 'consu',
            'is_storable': True, 'sale_ok': True,
        })
        self.product.default_code = 'TYR-1'
        supplier = self.env.ref('stock.stock_location_suppliers')
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': supplier.id,
            'location_dest_id': self.stock.id,
            'move_ids': [(0, 0, {'product_id': product.id, 'product_uom_qty': qty,
                                 'location_id': supplier.id, 'location_dest_id': self.stock.id})
                         for product, qty in ((self.product, 10), (other, 4), (untracked, 2))],
        })
        picking.action_confirm()
        return picking, other

    def test_template_rows_per_lot_count(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        picking, other = self._multi_receipt()
        upload = self.env['isl.lot.upload'].browse(picking.action_upload_lots()['res_id'])
        # one line per lot product, defaulting to one lot
        lines = {line.product_id: line for line in upload.template_line_ids}
        self.assertEqual(set(lines), {self.product, other})
        self.assertEqual(lines[self.product].lot_count, 1)
        lines[self.product].lot_count = 3
        blocks = self._template_blocks(self._template_rows(upload))
        product_row, lot_header, lots = blocks['TYR-1']
        self.assertEqual(product_row[1:5], ('Tyre 1000-20', self.product.uom_id.name, 10, '=SUM(C4:C6)'))
        self.assertEqual(lot_header[1:5], ('Lot', 'Qty', 'Manufacturing Date', 'Expiry Date'))
        # several lots: Qty left blank; a single lot: the whole demand
        self.assertEqual([row[1:3] for row in lots], [(None, None)] * 3)
        product_row, _lot_header, lots = blocks['TUB-1']
        self.assertEqual(product_row[3], 4)
        self.assertEqual([row[1:3] for row in lots], [(None, 4)])

    def test_filled_receipt_template_uploads(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        picking, other = self._multi_receipt()
        upload = self.env['isl.lot.upload'].browse(picking.action_upload_lots()['res_id'])
        upload.template_line_ids.filtered(lambda l: l.product_id == self.product).lot_count = 2

        def fill(sheet):
            # TYR-1: rows 2-5 (product, lot header, 2 lots), blank row 6, TUB-1: rows 7-9
            for cell, value in (('B4', 'T-1'), ('C4', 6), ('B5', 'T-2'), ('C5', 4), ('B9', 'U-1')):
                sheet[cell] = value
        self._filled_template(upload, fill)
        upload.action_preview()
        self.assertFalse(upload.rejected_line_ids, upload.rejected_line_ids.mapped('reason'))
        self.assertEqual(sorted((line.product_id.id, line.lot_name, line.quantity) for line in upload.valid_line_ids),
                         sorted([(self.product.id, 'T-1', 6), (self.product.id, 'T-2', 4), (other.id, 'U-1', 4)]))

    def test_template_lines_not_on_delivery(self):
        upload = self.env['isl.lot.upload'].browse(self._delivery(demand=3).action_upload_lots()['res_id'])
        self.assertFalse(upload.template_line_ids)

    def test_picking_wizard_several_products(self):
        picking, other = self._multi_receipt()
        self.assertTrue(picking.can_upload_lots)
        action = picking.action_upload_lots()
        self.assertEqual(action['target'], 'new')
        upload = self.env['isl.lot.upload'].browse(action['res_id'])
        self.assertFalse(upload.move_id)
        csv_file = '\n'.join([
            'Product Code,Product,Lot,Qty',
            'TYR-1,,T-1,6',
            'TYR-1,,T-2,4',
            ',Tube 1000-20,U-1,4',   # matched by name
            'TUB-1,,U-2,1',          # over the tube's demand of 4
            'TYR-1,,T-1,1',          # repeated for the same product
            'FLP-1,,F-1,1',          # not tracked by lots
            'XXX,,X-1,1',            # unknown product
            ',,Z-1,1',               # no product
        ])
        upload.write({'file': base64.b64encode(csv_file.encode()), 'file_name': 'lots.csv'})
        upload.action_dialog_preview()
        self.assertEqual((upload.total_count, upload.success_count, upload.product_count), (8, 3, 2))
        reasons = upload.rejected_line_ids.mapped('reason')
        self.assertTrue(any('Exceeds the demand of' in r for r in reasons))
        self.assertTrue(any('repeated' in r for r in reasons))
        self.assertTrue(any('not a saleable Goods product tracked By Lots' in r for r in reasons))
        self.assertTrue(any('not found' in r for r in reasons))
        self.assertTrue(any('Product is missing' in r for r in reasons))

        upload.action_dialog_confirm()
        self.assertEqual(upload.state, 'done')
        tyre = picking.move_ids.filtered(lambda m: m.product_id == self.product)
        tube = picking.move_ids.filtered(lambda m: m.product_id == other)
        self.assertEqual(sorted(self._names(tyre.move_line_ids)), ['T-1', 'T-2'])
        self.assertEqual(self._names(tube.move_line_ids), ['U-1'])
        self.assertEqual(upload.action_dialog_close(), {'type': 'ir.actions.act_window_close'})

    def test_picking_wizard_needs_product_column(self):
        picking, _other = self._multi_receipt()
        upload = self.env['isl.lot.upload'].browse(picking.action_upload_lots()['res_id'])
        upload.write({'file': base64.b64encode(b'Lot,Qty\nT-1,1\n'), 'file_name': 'lots.csv'})
        with self.assertRaises(UserError):
            upload.action_dialog_preview()

    def test_picking_template_and_cancel(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        picking, _other = self._multi_receipt()
        upload = self.env['isl.lot.upload'].browse(picking.action_upload_lots()['res_id'])
        blocks = self._template_blocks(self._template_rows(upload))
        self.assertEqual({code: (block[0][3], [row[2] for row in block[2]]) for code, block in blocks.items()},
                         {'TYR-1': (10, [10]), 'TUB-1': (4, [4])})
        # Cancelling the wizard leaves no upload behind.
        upload.action_dialog_cancel()
        self.assertFalse(upload.exists())
        self.assertEqual(picking.lot_upload_count, 0)

    def test_labels_render(self):
        picking = self._delivery(demand=3)
        upload = self._upload(picking, [('Lot', 'Qty'), ('LOT-C', 3)])
        upload.action_preview()
        upload.action_confirm()
        html, _ = self.env['ir.actions.report']._render_qweb_html(
            'isl_lot_upload.report_lot_upload_label', upload.ids)
        self.assertIn(b'LOT-C', html)
        html, _ = self.env['ir.actions.report']._render_qweb_html(
            'isl_lot_upload.report_picking_lot_label', picking.ids)
        self.assertIn(b'LOT-C', html)

    # ------------------------------------------------------------ manufacturing / expiry dates
    def _dated_product(self):
        return self.env['product.product'].create({
            'name': 'Dated Tyre', 'type': 'consu', 'is_storable': True, 'tracking': 'lot',
            'sale_ok': True, 'use_expiration_date': True, 'isl_use_mfg_date': True,
        })

    def _dated_receipt(self, product, demand=10):
        picking = self._receipt(demand=demand)
        picking.move_ids.product_id = product
        return picking

    def test_receipt_dates_go_to_new_lots(self):
        product = self._dated_product()
        picking = self._dated_receipt(product)
        upload = self._upload(picking, [
            ('Lot', 'Qty', 'Manufacturing Date', 'Expiry Date'),
            ('D-1', 4, '2026-09-01', '2028-08-31'),
            ('D-2', 3, '', '2028-01-01'),          # mfg date required for this product
            ('D-3', 2, 'not a date', ''),          # bad mfg date
            ('D-4', 1, '2026-09-01', '2025-01-01'),  # expires before it is made
            ('D-5', 2, '01/10/2026', '30/09/2028'),  # day first
        ])
        upload.action_preview()
        self.assertEqual(upload.valid_line_ids.mapped('lot_name'), ['D-1', 'D-5'])
        reasons = upload.rejected_line_ids.mapped('reason')
        self.assertTrue(any('Manufacturing Date is required' in r for r in reasons))
        self.assertTrue(any('is not a valid date' in r for r in reasons))
        self.assertTrue(any('before the Manufacturing Date' in r for r in reasons))
        d5 = upload.valid_line_ids.filtered(lambda line: line.lot_name == 'D-5')
        self.assertEqual(str(d5.mfg_date), '2026-10-01')
        self.assertEqual(str(d5.expiration_date.date()), '2028-09-30')
        upload.action_confirm()
        ml = picking.move_line_ids.filtered(lambda line: line.lot_name == 'D-1')
        self.assertEqual(str(ml.isl_mfg_date), '2026-09-01')
        self.assertEqual(str(ml.expiration_date.date()), '2028-08-31')
        res = picking.button_validate()
        self.env[res['res_model']].with_context(res['context']).create({}).process_cancel_backorder()
        lot = self.env['stock.lot'].search([('name', '=', 'D-1'), ('product_id', '=', product.id)])
        self.assertEqual(str(lot.isl_mfg_date), '2026-09-01')
        self.assertEqual(str(lot.expiration_date.date()), '2028-08-31')

    def test_receipt_xlsx_date_cells(self):
        if not openpyxl:
            self.skipTest('openpyxl not installed')
        import datetime
        product = self._dated_product()
        picking = self._dated_receipt(product, demand=5)
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(['Lot', 'Qty', 'Mfg Date', 'Expiration Date'])
        sheet.append(['X-1', 5, datetime.date(2026, 7, 15), datetime.datetime(2029, 7, 14)])
        buffer = io.BytesIO()
        workbook.save(buffer)
        upload = self.env['isl.lot.upload'].create({
            'picking_id': picking.id, 'move_id': picking.move_ids.id,
            'file': base64.b64encode(buffer.getvalue()), 'file_name': 'lots.xlsx',
        })
        upload.action_preview()
        self.assertEqual(upload.success_count, 1)
        upload.action_confirm()
        self.assertEqual(str(picking.move_line_ids.isl_mfg_date), '2026-07-15')
        self.assertEqual(str(picking.move_line_ids.expiration_date.date()), '2029-07-14')

    def test_expiry_is_local_midnight(self):
        self.env.user.tz = 'Asia/Dhaka'
        product = self._dated_product()
        picking = self._dated_receipt(product, demand=1)
        upload = self._upload(picking, [('Lot', 'Qty', 'Mfg Date', 'Expiry Date'), ('TZ-1', 1, '2026-09-01', '2028-08-31')])
        upload.action_preview()
        # Dhaka midnight of 31 Aug is 18:00 UTC on 30 Aug, so the user sees 31 Aug 00:00.
        self.assertEqual(str(upload.valid_line_ids.expiration_date), '2028-08-30 18:00:00')

    def test_delivery_shows_lot_dates(self):
        self.lots['LOT-C'].write({'isl_mfg_date': '2026-01-05'})
        picking = self._delivery(demand=3)
        # Dates in the file are ignored on a delivery: the lot keeps its own.
        upload = self._upload(picking, [('Lot', 'Qty', 'Manufacturing Date'), ('LOT-C', 3, '2020-01-01')])
        upload.action_preview()
        self.assertEqual(str(upload.valid_line_ids.mfg_date), '2026-01-05')
        upload.action_confirm()
        self.assertEqual(str(picking.move_line_ids.isl_mfg_date), '2026-01-05')
        self.assertEqual(str(self.lots['LOT-C'].isl_mfg_date), '2026-01-05')

    # ------------------------------------------------------------ regressions
    def test_stock_user_can_cancel_and_upload(self):
        user = self.env['res.users'].create({
            'name': 'Stock User', 'login': 'lot_upload_stock_user',
            'group_ids': [(6, 0, [self.env.ref('stock.group_stock_user').id])],
        })
        picking = self._delivery(demand=3).with_user(user)
        upload = self.env['isl.lot.upload'].browse(picking.action_upload_lots()['res_id']).with_user(user)
        upload.action_dialog_cancel()
        self.assertFalse(upload.exists())
        upload = self.env['isl.lot.upload'].browse(
            picking.move_ids.action_open_lot_import()['res_id']).with_user(user)
        upload.write({'file': base64.b64encode(b'Lot,Qty\nLOT-C,3\n'), 'file_name': 'lots.csv'})
        upload.action_dialog_preview()
        upload.action_dialog_confirm()
        self.assertEqual(upload.state, 'done')
        with self.assertRaises(UserError):
            upload.unlink()

    def test_expired_lot_rejected_on_delivery(self):
        product = self._dated_product()
        lot = self.env['stock.lot'].create({
            'name': 'OLD-1', 'product_id': product.id, 'expiration_date': '2020-01-01 00:00:00'})
        self.env['stock.quant']._update_available_quantity(product, self.stock, 5, lot_id=lot)
        picking = self._delivery(demand=2, confirm=False)
        picking.move_ids.product_id = product
        picking.action_confirm()
        upload = self._upload(picking, [('Lot', 'Qty'), ('OLD-1', 2)])
        upload.action_preview()
        self.assertIn('expired', upload.rejected_line_ids.reason)

    def test_owned_stock_not_taken(self):
        owner = self.env['res.partner'].create({'name': 'Consignor'})
        lot = self.env['stock.lot'].create({'name': 'OWN-1', 'product_id': self.product.id})
        self.env['stock.quant']._update_available_quantity(
            self.product, self.stock, 4, lot_id=lot, owner_id=owner)
        picking = self._delivery(demand=2, confirm=False)
        picking.move_ids.restrict_partner_id = self.customer
        picking.action_confirm()
        upload = self._upload(picking, [('Lot', 'Qty'), ('OWN-1', 2)])
        upload.action_preview()
        self.assertIn('is free in', upload.rejected_line_ids.reason)

    def test_receipt_same_product_twice(self):
        supplier = self.env.ref('stock.stock_location_suppliers')
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': supplier.id, 'location_dest_id': self.stock.id,
            'move_ids': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': qty,
                                 'location_id': supplier.id, 'location_dest_id': self.stock.id})
                         for qty in (3, 4)],
        })
        self.product.default_code = 'TYR-1'
        picking.action_confirm()
        upload = self.env['isl.lot.upload'].browse(picking.action_upload_lots()['res_id'])
        upload.write({'file': base64.b64encode(b'Product Code,Lot,Qty\nTYR-1,A-1,5\nTYR-1,A-2,2\n'),
                      'file_name': 'lots.csv'})
        # 7 = 3 + 4: the two lines of the product share the file.
        upload.action_dialog_preview()
        self.assertEqual(upload.success_count, 2)
        upload.action_dialog_confirm()
        self.assertEqual(sum(picking.move_ids.move_line_ids.mapped('quantity')), 7)
        self.assertEqual(sorted(self._names(picking.move_line_ids)), ['A-1', 'A-2'])

    def test_receipt_existing_lot_shows_name_and_decimal_comma(self):
        picking = self._receipt(demand=10)
        upload = self._upload(picking, [('Lot;Qty',), ('LOT-A;1,5',), ('NEW-9;1.000',)])
        upload.action_preview()
        self.assertEqual(upload.valid_line_ids.mapped('quantity'), [1.5, 1.0])
        upload.action_confirm()
        ml = picking.move_line_ids.filtered(lambda line: line.lot_id == self.lots['LOT-A'])
        self.assertEqual(ml.lot_name, 'LOT-A')

    def test_preview_queries_do_not_grow_with_rows(self):
        names = ['Q-%03d' % i for i in range(60)]
        for name in names:
            lot = self.env['stock.lot'].create({'name': name, 'product_id': self.product.id})
            self.env['stock.quant']._update_available_quantity(self.product, self.stock, 1, lot_id=lot)
        counts = []
        for size in (5, 60):
            picking = self._delivery(demand=60)
            upload = self._upload(picking, [('Lot', 'Qty')] + [(name, 1) for name in names[:size]])
            upload.flush_recordset()
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            upload.action_preview()
            self.env.flush_all()
            counts.append(self.env.cr.sql_log_count - before)
        self.assertLess(counts[1] - counts[0], 15, counts)
