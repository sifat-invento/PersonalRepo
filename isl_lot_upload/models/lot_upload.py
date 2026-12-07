import base64
import csv
import datetime
import io
import re
from collections import defaultdict

import pytz
from dateutil import parser as dparser
from dateutil.relativedelta import relativedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero
from odoo.tools.misc import get_lang

try:
    import openpyxl
except ImportError:
    openpyxl = None

try:
    import xlsxwriter
    from xlsxwriter.utility import xl_rowcol_to_cell
except ImportError:
    xlsxwriter = None

ALLOWED_PICKING_STATES = ('confirmed', 'waiting', 'assigned')
TEMPLATE_PREFIX = 'Lot Upload Template - '

# Header name (lower case) -> column key. Free Qty / Demand of the template are info only.
HEADER_KEYS = {
    'product code': 'code', 'code': 'code', 'internal reference': 'code', 'default code': 'code',
    'reference': 'code', 'sku': 'code',
    'product': 'product', 'product name': 'product',
    'lot': 'lot', 'lot number': 'lot', 'lot no': 'lot', 'lot name': 'lot', 'batch': 'lot',
    'lot/serial number': 'lot', 'lot/batch': 'lot',
    'qty': 'qty', 'quantity': 'qty',
    'manufacturing date': 'mfg_date', 'mfg date': 'mfg_date', 'mfg': 'mfg_date',
    'mfd': 'mfg_date', 'production date': 'mfg_date',
    'expiry date': 'expiration_date', 'expiration date': 'expiration_date', 'exp date': 'expiration_date',
    'expiry': 'expiration_date',
}


class IslLotUpload(models.Model):
    _name = 'isl.lot.upload'
    _description = 'Lot Upload'
    _inherit = ['mail.thread']
    _order = 'upload_date desc, id desc'

    name = fields.Char(default=lambda self: self.env._("New"), readonly=True, copy=False)
    picking_id = fields.Many2one('stock.picking', string="Transfer", required=True, ondelete='cascade', index=True)
    picking_type_code = fields.Selection(related='picking_id.picking_type_code')
    # set null: the line can be merged into another one of the same product
    move_id = fields.Many2one('stock.move', string="Operation Line", ondelete='set null')
    product_id = fields.Many2one('product.product', compute='_compute_product_id', store=True)
    demand_qty = fields.Float(related='move_id.product_uom_qty', string="Demand")
    product_uom_id = fields.Many2one(related='move_id.product_uom')
    location_id = fields.Many2one('stock.location', compute='_compute_location_id', store=True)
    mode = fields.Selection([
        ('replace', "Replace the lots"),
        ('update', "Add / update lots"),
    ], default='replace', required=True,
        help="Replace: the product's lots on the transfer become the lots of the file.\n"
             "Add / update: lots in the file are added or their quantity changed; other lots stay.")
    file = fields.Binary(string="File", attachment=True)
    file_name = fields.Char()
    user_id = fields.Many2one('res.users', string="Uploaded By", default=lambda self: self.env.user, readonly=True)
    upload_date = fields.Datetime(default=fields.Datetime.now, readonly=True)
    state = fields.Selection([
        ('draft', "Draft"),
        ('preview', "Preview"),
        ('done', "Uploaded"),
    ], default='draft', required=True, readonly=True, tracking=True)
    line_ids = fields.One2many('isl.lot.upload.line', 'upload_id', string="Rows")
    template_line_ids = fields.One2many('isl.lot.upload.template.line', 'upload_id', string="Template Lots")
    valid_line_ids = fields.One2many('isl.lot.upload.line', 'upload_id', domain=[('status', '=', 'valid')])
    rejected_line_ids = fields.One2many('isl.lot.upload.line', 'upload_id', domain=[('status', '=', 'rejected')])
    total_count = fields.Integer(compute='_compute_counts', store=True, string="Total Rows")
    success_count = fields.Integer(compute='_compute_counts', store=True, string="Uploaded")
    rejected_count = fields.Integer(compute='_compute_counts', store=True, string="Rejected")
    product_count = fields.Integer(compute='_compute_counts', store=True, string="Products")
    uploaded_qty = fields.Float(compute='_compute_counts', store=True, string="Uploaded Qty", digits='Product Unit')

    @api.depends('move_id')
    def _compute_product_id(self):
        for upload in self:
            if upload.move_id:  # kept when the line is merged away
                upload.product_id = upload.move_id.product_id

    @api.depends('picking_id.location_id', 'picking_id.location_dest_id', 'picking_id.picking_type_code')
    def _compute_location_id(self):
        for upload in self:
            picking = upload.picking_id
            upload.location_id = picking.location_dest_id if picking.picking_type_code == 'incoming' else picking.location_id

    @api.depends('line_ids.status', 'line_ids.quantity', 'line_ids.product_id')
    def _compute_counts(self):
        for upload in self:
            valid = upload.line_ids.filtered(lambda line: line.status == 'valid')
            upload.total_count = len(upload.line_ids)
            upload.success_count = len(valid)
            upload.rejected_count = len(upload.line_ids) - len(valid)
            upload.product_count = len(valid.product_id)
            upload.uploaded_qty = sum(valid.mapped('quantity'))

    @api.model_create_multi
    def create(self, vals_list):
        uploads = super().create(vals_list)
        for upload in uploads.filtered(lambda u: u._is_receipt() and not u.template_line_ids):
            upload.template_line_ids = [Command.create({
                'product_id': product.id,
                'uom_id': moves[0].product_uom.id,
                'demand_qty': sum(moves.mapped('product_uom_qty')),
            }) for product, moves in upload._moves_by_product().items() if self._is_lot_product(product)]
        return uploads

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if not self.env.user.has_group('stock.group_stock_manager') and any(u.state == 'done' for u in self):
            raise UserError(self.env._("An uploaded lot upload is kept as history; only an Inventory Administrator can delete it."))

    @api.autovacuum
    def _gc_unfinished_uploads(self):
        """Uploads whose dialog was closed without Import or Cancel."""
        self.search([('state', '!=', 'done'),
                     ('create_date', '<', fields.Datetime.now() - relativedelta(days=1))]).unlink()

    # ------------------------------------------------------------ helpers
    @api.model
    def _is_lot_product(self, product):
        return product.type == 'consu' and product.is_storable and product.tracking == 'lot' and product.sale_ok

    def _is_receipt(self):
        return self.picking_id.picking_type_code == 'incoming'

    def _check_picking(self):
        self.ensure_one()
        picking = self.picking_id
        if picking.picking_type_code not in ('incoming', 'outgoing'):
            raise UserError(self.env._("Lots can only be uploaded on a receipt or a delivery."))
        if picking.state not in ALLOWED_PICKING_STATES:
            raise UserError(self.env._(
                "Lots can only be uploaded on a Waiting or Ready transfer; %(name)s is %(state)s.",
                name=picking.name,
                state=dict(picking._fields['state']._description_selection(self.env)).get(picking.state)))
        if self.move_id:
            if self.move_id.state in ('done', 'cancel'):
                raise UserError(self.env._("This operation line is already done or cancelled."))
            if not self._is_lot_product(self.move_id.product_id):
                raise UserError(self.env._(
                    "%s is not a saleable Goods product tracked By Lots.", self.move_id.product_id.display_name))

    def _moves_by_product(self):
        """{product: moves} the file rows can go to: the upload's line, or every open line of the transfer."""
        self.ensure_one()
        moves = self.move_id
        if not moves:
            moves = self.picking_id.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
            if self.product_id:  # line upload whose line was merged on confirmation
                moves = moves.filtered(lambda m: m.product_id == self.product_id)
        res = defaultdict(lambda: self.env['stock.move'])
        for move in moves.sorted('id'):
            res[move.product_id] |= move
        return res

    def _free_stock(self, moves_by_product, lots=None):
        """{(product, lot): [(quant, free qty)]} at the source location of each product's lines, in
        the product's UoM. The lines' own reservation counts as free: the upload replaces it.
        Without `lots`, every lot in stock."""
        res = defaultdict(list)
        if lots is not None and not lots:
            return res
        own = defaultdict(float)
        products_by_location = defaultdict(lambda: self.env['product.product'])
        for product, moves in moves_by_product.items():
            products_by_location[moves[0].location_id] |= product
            for ml in moves.move_line_ids:
                if ml.lot_id:
                    own[ml.location_id, ml.lot_id, ml.package_id, ml.owner_id] += ml.quantity_product_uom
        for location, products in products_by_location.items():
            domain = [
                ('product_id', 'in', products.ids),
                ('location_id', 'child_of', location.id),
                ('location_id.usage', '=', 'internal'),
                ('quantity', '>', 0),
                ('lot_id', 'in', lots.ids) if lots is not None else ('lot_id', '!=', False),
            ]
            for quant in self.env['stock.quant'].search(domain, order='location_id, id'):
                owner = moves_by_product[quant.product_id][0].restrict_partner_id
                if owner and quant.owner_id != owner:
                    continue
                key = (quant.location_id, quant.lot_id, quant.package_id, quant.owner_id)
                res[quant.product_id, quant.lot_id].append(
                    (quant, quant.quantity - quant.reserved_quantity + own.get(key, 0.0)))
        return res

    def _date_options(self, texts):
        """Day / month order of the text dates of a file: the first date that settles it
        (a day over 12 or a month-first value), else the user's language date format."""
        for text in texts:
            parts = re.findall(r'[^-/. ]+', text)
            if len(parts) >= 2 and parts[0].isdigit() and int(parts[0]) <= 31:
                if int(parts[0]) > 12:
                    return {'dayfirst': True}
                if parts[1].isdigit() and int(parts[1]) > 12:
                    return {}
        if re.match('^%[djaA]', get_lang(self.env).date_format):
            return {'dayfirst': True}
        return {}

    def _parse_date(self, value, options):
        """A date from a cell: a real date, an ISO date, or text read with the file's day / month order."""
        if value in (None, ''):
            return None
        if isinstance(value, datetime.datetime):
            return value.date()
        if isinstance(value, datetime.date):
            return value
        text = str(value).strip()
        if not text:
            return None
        if re.match(r'^\d{4}-\d{1,2}-\d{1,2}', text):
            return datetime.datetime.strptime(text[:10].strip(), '%Y-%m-%d').date()
        return dparser.parse(text, **options).date()

    def _local_midnight(self, date):
        """A date as the UTC datetime of its midnight in the user's timezone, as the date picker stores it."""
        if not date:
            return False
        local = pytz.timezone(self.env.user.tz or 'UTC').localize(datetime.datetime.combine(date, datetime.time.min))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def _local_date(self, value):
        return value and fields.Datetime.context_timestamp(self, value).date()

    @staticmethod
    def _parse_qty(value):
        """A number from a cell; in text, `1,000` is a thousand and `1,5` is one and a half."""
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value or '').strip().replace(' ', '')
        if ',' in text:
            if '.' in text or re.fullmatch(r'\d{1,3}(,\d{3})+', text):
                text = text.replace(',', '')
            else:
                text = text.replace(',', '.')
        try:
            return float(text)
        except ValueError:
            return 0.0

    @staticmethod
    def _cell_text(value):
        if value is None:
            return ''
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value).strip()

    def _read_rows(self):
        """(row number, [cell values]) of the first sheet of an .xlsx, or of a .csv."""
        self.ensure_one()
        if not self.file:
            raise UserError(self.env._("Choose a file to upload."))
        content = base64.b64decode(self.file)
        name = (self.file_name or '').lower()
        if name.endswith('.csv') or name.endswith('.txt'):
            try:
                text = content.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = content.decode('latin-1')
            try:
                dialect = csv.Sniffer().sniff(text.split('\n', 1)[0], delimiters=',;\t')
            except csv.Error:
                dialect = csv.excel
            return list(enumerate(csv.reader(io.StringIO(text), dialect), start=1))
        if name.endswith('.xlsx'):
            if not openpyxl:
                raise UserError(self.env._("The openpyxl library is needed to read .xlsx files."))
            try:
                workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            except Exception:
                raise UserError(self.env._("The file could not be read as an .xlsx workbook."))
            try:
                sheet = workbook.worksheets[0]
                return [(index, list(row)) for index, row in enumerate(sheet.iter_rows(values_only=True), start=1)]
            finally:
                workbook.close()
        raise UserError(self.env._("Upload an .xlsx or a .csv file."))

    def _header_columns(self, row):
        """{column key: index} of a header row."""
        columns = {}
        for index, title in enumerate(row):
            key = HEADER_KEYS.get(self._cell_text(title).lower().rstrip(':.').strip())
            if key and key not in columns:
                columns[key] = index
        return columns

    def _parse_file(self):
        """[(row number, {column key: value})] for the data rows of the file."""
        rows = [(number, row) for number, row in self._read_rows()
                if any(self._cell_text(cell) for cell in row)]
        if not rows:
            raise UserError(self.env._("The file is empty."))
        _number, header = rows[0]
        columns = self._header_columns(header)
        if 'lot' not in columns and ('code' in columns or 'product' in columns):
            return self._parse_grouped_rows(rows[1:], columns)
        if 'lot' not in columns or 'qty' not in columns:
            raise UserError(self.env._("The first row of the file needs a Lot column and a Qty column."))
        if not self.move_id and 'code' not in columns and 'product' not in columns:
            raise UserError(self.env._(
                "The file needs a Product Code (or Product) column to upload several products at once."))
        data = []
        for number, row in rows[1:]:
            values = {key: row[index] if index < len(row) else None for key, index in columns.items()}
            if not self._cell_text(values['qty']):
                continue  # a blank Qty skips the row
            data.append((number, values))
        return data

    def _parse_grouped_rows(self, rows, product_columns):
        """Rows of the template layout: a product row, its Lot / Qty header row, then its lots."""
        lot_headers = [{'lot', 'qty'} <= set(columns) and columns
                       for columns in (self._header_columns(row) for _number, row in rows)]
        if not any(lot_headers):
            raise UserError(self.env._("Each product of the file needs a Lot / Qty header row under it."))
        data = []
        product_values, lot_columns = {}, None
        for position, (number, row) in enumerate(rows):
            if lot_headers[position]:
                lot_columns = lot_headers[position]
                continue
            if position + 1 < len(rows) and lot_headers[position + 1]:
                product_values = {key: row[index] if index < len(row) else None
                                  for key, index in product_columns.items() if key in ('code', 'product')}
                continue
            if not lot_columns:
                continue
            values = {key: row[index] if index < len(row) else None for key, index in lot_columns.items()}
            if not self._cell_text(values['qty']):
                continue  # a blank Qty skips the row
            values.update(product_values)
            data.append((number, values))
        return data

    # ------------------------------------------------------------ preview
    def _product_finder(self, products):
        """Finds a product of the transfer by Product Code, else by full name, else by name when unique."""
        by_code, by_display, by_name = {}, {}, defaultdict(list)
        for product in products:
            if product.default_code:
                by_code.setdefault(product.default_code.lower(), product)
            by_display.setdefault(product.display_name.lower(), product)
            by_name[product.name.lower()].append(product)

        def find(code, name):
            if code:
                return by_code.get(code.lower())
            name = name.lower()
            return by_display.get(name) or (len(by_name.get(name, [])) == 1 and by_name[name][0]) or None
        return find

    def _kept_qty(self, moves, file_lot_names):
        """Quantity, in the product UoM, the update mode keeps on `moves`: lots not in the file."""
        if self.mode != 'update':
            return 0.0
        return sum(ml.quantity_product_uom for ml in moves.move_line_ids
                   if (ml.lot_id or ml.lot_name) and (ml.lot_id.name or ml.lot_name) not in file_lot_names)

    def _prepare_line_vals(self, data):
        self.ensure_one()
        receipt = self._is_receipt()
        moves_by_product = self._moves_by_product()
        find_product = self._product_finder(list(moves_by_product))
        date_options = self._date_options([
            values[key] for _number, values in data for key in ('mfg_date', 'expiration_date')
            if isinstance(values.get(key), str) and values[key].strip()])
        now = fields.Datetime.now()

        # First pass: product and lot name of each row, so lots and stock are read in one go.
        rows = []
        for number, values in data:
            code = self._cell_text(values.get('code'))
            name = self._cell_text(values.get('product'))
            product = self.move_id.product_id if self.move_id else (code or name) and find_product(code, name)
            rows.append((number, values, code, name, product or None, self._cell_text(values.get('lot'))))
        file_lots = defaultdict(set)
        for _number, _values, _code, _name, product, lot_name in rows:
            if product and lot_name:
                file_lots[product].add(lot_name)
        products = self.env['product.product'].union(*file_lots)
        lots_by_key = {}
        if products:
            company = self.picking_id.company_id
            for lot in self.env['stock.lot'].search([
                ('product_id', 'in', products.ids),
                ('name', 'in', list(set().union(*file_lots.values()))),
                ('company_id', 'in', [False, company.id]),
            ], order='company_id'):  # a lot of the company wins over a shared one
                lots_by_key.setdefault((lot.product_id, lot.name), lot)
        lots = self.env['stock.lot'].union(*lots_by_key.values())
        free_stock = {} if receipt else self._free_stock(
            {p: m for p, m in moves_by_product.items() if p in file_lots}, lots)

        seen = {}  # (product, lot name) -> first row
        totals = {}  # product -> quantity counted against its demand, in the product UoM
        vals_list = []
        for number, values, code, name, product, lot_name in rows:
            raw_qty = self._cell_text(values.get('qty'))
            vals = {'upload_id': self.id, 'row_number': number, 'lot_name': lot_name, 'raw_qty': raw_qty,
                    'raw_product': ' '.join(filter(None, [code, name])), 'status': 'rejected'}
            vals_list.append(vals)

            # Product
            if not self.move_id:
                if not code and not name:
                    vals['reason'] = self.env._("Product is missing.")
                    continue
                if not product:
                    vals['reason'] = self.env._("Product %s not found on this transfer.", code or name)
                    continue
                if not self._is_lot_product(product):
                    vals['reason'] = self.env._("%s is not a saleable Goods product tracked By Lots.", product.display_name)
                    continue
            moves = moves_by_product[product]
            uom = moves[0].product_uom
            vals.update(product_id=product.id, move_id=moves[0].id)

            # Lot and Qty
            if not lot_name:
                vals['reason'] = self.env._("Lot is missing.")
                continue
            qty = self._parse_qty(values.get('qty'))
            if qty <= 0 or float_is_zero(qty, precision_rounding=uom.rounding):
                vals['reason'] = self.env._("Qty %s is not a positive number.", raw_qty)
                continue
            vals['quantity'] = qty
            if (product, lot_name) in seen:
                vals['reason'] = self.env._("Lot %(lot)s is repeated in the file (row %(row)s).",
                                            lot=lot_name, row=seen[(product, lot_name)])
                continue
            seen[(product, lot_name)] = number

            # Lot and its dates
            lot = lots_by_key.get((product, lot_name), self.env['stock.lot'])
            vals['lot_id'] = lot.id
            try:
                mfg_date = self._parse_date(values.get('mfg_date'), date_options)
            except (ValueError, OverflowError):
                vals['reason'] = self.env._("Manufacturing Date %s is not a valid date.",
                                            self._cell_text(values.get('mfg_date')))
                continue
            try:
                expiration_date = self._parse_date(values.get('expiration_date'), date_options)
            except (ValueError, OverflowError):
                vals['reason'] = self.env._("Expiry Date %s is not a valid date.",
                                            self._cell_text(values.get('expiration_date')))
                continue
            if not receipt or lot:
                # An existing lot keeps its own dates; the file only fills the missing ones.
                mfg_date = lot.isl_mfg_date or (receipt and mfg_date) or False
                expiration_date = self._local_date(lot.expiration_date) or (receipt and expiration_date) or False
            if not product.use_expiration_date:
                expiration_date = False
            vals.update(mfg_date=mfg_date or False,
                        expiration_date=self._local_midnight(expiration_date))

            qty_product = uom._compute_quantity(qty, product.uom_id)
            if receipt:
                if product.isl_use_mfg_date and not mfg_date:
                    vals['reason'] = self.env._("Manufacturing Date is required for %s.", product.display_name)
                    continue
                if mfg_date and expiration_date and expiration_date < mfg_date:
                    vals['reason'] = self.env._("Expiry Date is before the Manufacturing Date.")
                    continue
            else:
                if not lot:
                    vals['reason'] = self.env._("Lot %(lot)s does not exist for %(product)s.",
                                                lot=lot_name, product=product.display_name)
                    continue
                if product.use_expiration_date and lot.expiration_date and lot.expiration_date <= now:
                    vals['reason'] = self.env._("Lot %(lot)s expired on %(date)s.",
                                                lot=lot_name, date=self._local_date(lot.expiration_date))
                    continue
                free = sum(free_qty for _quant, free_qty in free_stock.get((product, lot), []))
                if float_compare(qty_product, free, precision_rounding=product.uom_id.rounding) > 0:
                    vals['reason'] = self.env._(
                        "Only %(free)s %(uom)s of lot %(lot)s is free in %(location)s.",
                        free=round(max(free, 0), 4), uom=product.uom_id.name, lot=lot_name,
                        location=moves[0].location_id.display_name)
                    continue

            # Demand, of all the lines of the product
            if product not in totals:
                totals[product] = self._kept_qty(moves, file_lots[product])
            demand = sum(m.product_qty for m in moves)
            if float_compare(totals[product] + qty_product, demand, precision_rounding=product.uom_id.rounding) > 0:
                vals['reason'] = self.env._(
                    "Exceeds the demand of %(demand)s %(uom)s (%(done)s already uploaded).",
                    demand=product.uom_id._compute_quantity(demand, uom),
                    uom=uom.name, done=product.uom_id._compute_quantity(totals[product], uom))
                continue
            totals[product] += qty_product
            vals.update(status='valid', reason=False)
        return vals_list

    def action_preview(self):
        for upload in self:
            if upload.state == 'done':
                raise UserError(self.env._("%s is already uploaded.", upload.name))
            upload._check_picking()
            data = upload._parse_file()
            upload.line_ids.unlink()
            self.env['isl.lot.upload.line'].create(upload._prepare_line_vals(data))
            upload.state = 'preview'
        return True

    # ------------------------------------------------------------ confirm
    def _apply(self):
        self.ensure_one()
        receipt = self._is_receipt()
        lines_by_product = defaultdict(lambda: self.env['isl.lot.upload.line'])
        for line in self.valid_line_ids:
            lines_by_product[line.product_id] |= line
        moves_by_product = self._moves_by_product()
        missing = [p.display_name for p in lines_by_product if p not in moves_by_product]
        if missing:
            raise UserError(self.env._("%s is no longer on the transfer; preview the file again.", ", ".join(missing)))

        capacity = {}  # move -> quantity it can still take, in the product UoM
        for product, lines in lines_by_product.items():
            moves = moves_by_product[product]
            names = set(lines.mapped('lot_name'))
            if self.mode == 'replace':
                moves.move_line_ids.unlink()
            else:
                moves.move_line_ids.filtered(
                    lambda ml: not (ml.lot_id or ml.lot_name) or (ml.lot_id.name or ml.lot_name) in names).unlink()
            for move in moves:
                capacity[move] = move.product_qty - sum(move.move_line_ids.mapped('quantity_product_uom'))

        free_stock = {} if receipt else self._free_stock(
            {p: moves_by_product[p] for p in lines_by_product}, self.valid_line_ids.lot_id)
        vals_list = []
        lot_dates = []
        for product, lines in lines_by_product.items():
            moves = moves_by_product[product]
            rounding = product.uom_id.rounding
            for line in lines:
                needed = moves[0].product_uom._compute_quantity(line.quantity, product.uom_id)
                if receipt:
                    sources = [(None, needed)]
                    if line.lot_id:
                        dates = {}
                        if line.mfg_date and not line.lot_id.isl_mfg_date:
                            dates['isl_mfg_date'] = line.mfg_date
                        if line.expiration_date and not line.lot_id.expiration_date:
                            dates['expiration_date'] = line.expiration_date
                        if dates:
                            lot_dates.append((line.lot_id, dates))
                else:
                    sources = free_stock.get((product, line.lot_id), [])
                for quant, free in sources:
                    for move in moves:
                        if float_compare(needed, 0, precision_rounding=rounding) <= 0:
                            break
                        take = min(free, needed, capacity[move])
                        if float_compare(take, 0, precision_rounding=rounding) <= 0:
                            continue
                        vals = move._prepare_move_line_vals(quantity=take, reserved_quant=quant)
                        if receipt:
                            vals.update(lot_name=line.lot_name, isl_mfg_date=line.mfg_date)
                            if line.lot_id:
                                vals['lot_id'] = line.lot_id.id
                            elif line.expiration_date:
                                vals['expiration_date'] = line.expiration_date
                        vals_list.append(vals)
                        capacity[move] -= take
                        free -= take
                        needed -= take
                if float_compare(needed, 0, precision_rounding=rounding) > 0:
                    raise UserError(self.env._(
                        "Lot %s no longer fits (free stock or demand changed); preview the file again.",
                        line.lot_name))
        for lot, dates in lot_dates:
            lot.write(dates)
        self.env['stock.move.line'].create(vals_list)

    def action_confirm(self):
        for upload in self:
            if upload.state != 'preview':
                raise UserError(self.env._("Preview the file before importing it."))
            if not upload.valid_line_ids:
                raise UserError(self.env._("No row of the file is valid, nothing to import."))
            upload._check_picking()
            upload._apply()
            upload.write({
                'state': 'done',
                'upload_date': fields.Datetime.now(),
                'name': self.env['ir.sequence'].next_by_code('isl.lot.upload') or upload.name,
            })
            upload.picking_id.message_post(body=self.env._(
                "Lots uploaded with %(upload)s: %(valid)s row(s) applied, %(rejected)s rejected.",
                upload=upload._get_html_link(), valid=upload.success_count, rejected=upload.rejected_count))
        return True

    # ------------------------------------------------------------ dialog
    def _action_open_dialog(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Upload Lots"),
            'res_model': 'isl.lot.upload',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('isl_lot_upload.view_isl_lot_upload_import_form').id, 'form')],
            'target': 'new',
            'context': dict(self.env.context, dialog_size='large' if self.state == 'draft' else 'extra-large'),
        }

    def _action_back(self):
        if self.move_id:
            return self.move_id.action_show_details()
        return {'type': 'ir.actions.act_window_close'}

    def action_dialog_preview(self):
        self.action_preview()
        return self._action_open_dialog()

    def action_dialog_confirm(self):
        self.action_confirm()
        return self._action_open_dialog()

    def action_dialog_reset(self):
        self.line_ids.unlink()
        self.state = 'draft'
        return self._action_open_dialog()

    def action_dialog_close(self):
        return self._action_back()

    def action_dialog_cancel(self):
        self.ensure_one()
        action = self._action_back()
        if self.state != 'done':
            self.unlink()
        return action

    def action_print_labels(self):
        return self.env.ref('isl_lot_upload.action_report_lot_upload_label').report_action(self)

    # ------------------------------------------------------------ template
    def _template_blocks(self):
        """Lot header, its columns to fill and one block per product of the template:
        (product, uom, demand, lot rows). The free lots on a delivery, the lots asked
        for on the upload's template lines on a receipt."""
        self.ensure_one()
        moves_by_product = {p: m for p, m in self._moves_by_product().items() if self._is_lot_product(p)}
        blocks = []
        if self._is_receipt():
            for line in self.template_line_ids.filtered(lambda l: l.product_id in moves_by_product):
                count = max(line.lot_count, 1)
                # one lot takes the whole demand; several lots get their own Qty
                qty = line.demand_qty if count == 1 and line.demand_qty > 0 else None
                blocks.append((line.product_id, line.uom_id, line.demand_qty,
                               [[None, qty, None, None] for _index in range(count)]))
            return ['Lot', 'Qty', 'Manufacturing Date', 'Expiry Date'], {0, 1, 2, 3}, blocks
        free = defaultdict(float)
        for (product, lot), quants in self._free_stock(moves_by_product).items():
            free[product, lot] += sum(qty for _quant, qty in quants)
        for product, moves in moves_by_product.items():
            uom = moves[0].product_uom
            lots = [[lot.name, product.uom_id._compute_quantity(qty, uom), None, lot.isl_mfg_date or None,
                     self._local_date(lot.expiration_date) or None]
                    for (lot_product, lot), qty in sorted(free.items(), key=lambda item: item[0][1].name)
                    if lot_product == product and qty > 0]
            blocks.append((product, uom, sum(moves.mapped('product_uom_qty')), lots))
        return ['Lot', 'Free Qty', 'Qty', 'Manufacturing Date', 'Expiry Date'], {2}, blocks

    def action_download_template(self):
        self.ensure_one()
        if not xlsxwriter:
            raise UserError(self.env._("The xlsxwriter library is needed to build the template."))
        lot_header, input_cols, blocks = self._template_blocks()
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {'in_memory': True})
        sheet = workbook.add_worksheet('Lots')
        border = {'border': 1, 'border_color': '#D0D0D0'}
        head = workbook.add_format({**border, 'bold': True, 'bg_color': '#D9D9D9'})
        product_cell = workbook.add_format({**border, 'bold': True, 'bg_color': '#E9ECEF'})
        total_cell = workbook.add_format({**border, 'bold': True, 'bg_color': '#E9ECEF', 'num_format': '0.##'})
        info_head = workbook.add_format({**border, 'bold': True, 'bg_color': '#F2F2F2'})
        input_head = workbook.add_format({**border, 'bold': True, 'bg_color': '#FFE699'})
        info_cell = workbook.add_format({**border, 'font_color': '#495057'})
        info_date = workbook.add_format({**border, 'font_color': '#495057', 'num_format': 'dd-mm-yyyy'})
        input_cell = workbook.add_format({**border, 'bg_color': '#FFF9E6'})
        input_date = workbook.add_format({**border, 'bg_color': '#FFF9E6', 'num_format': 'dd-mm-yyyy'})
        qty_index = lot_header.index('Qty')
        date_cols = {lot_header.index('Manufacturing Date'), lot_header.index('Expiry Date')}
        sheet.write_row(0, 0, ['Product Code', 'Product', 'UoM', 'Demand', 'Total Qty'], head)
        row = 1
        for product, uom, demand, lots in blocks:
            first, last = row + 2, row + 1 + max(len(lots), 1)
            qty_col = 1 + qty_index
            sheet.write_row(row, 0, [product.default_code or '', product.name, uom.name, demand], product_cell)
            sheet.write_formula(row, 4, '=SUM(%s:%s)' % (xl_rowcol_to_cell(first, qty_col), xl_rowcol_to_cell(last, qty_col)),
                                total_cell, sum(lot[qty_index] or 0 for lot in lots))
            for col, title in enumerate(lot_header):
                sheet.write(row + 1, 1 + col, title, input_head if col in input_cols else info_head)
            for offset, lot in enumerate(lots or [[None] * len(lot_header)]):
                for col, value in enumerate(lot):
                    editable = col in input_cols
                    cell_format = (input_date if editable else info_date) if col in date_cols else \
                        (input_cell if editable else info_cell)
                    if isinstance(value, datetime.date):
                        value = datetime.datetime.combine(value, datetime.time.min)
                        sheet.write_datetime(first + offset, 1 + col, value, cell_format)
                    elif value is not None:
                        sheet.write(first + offset, 1 + col, value, cell_format)
                    else:
                        sheet.write_blank(first + offset, 1 + col, None, cell_format)
            sheet.data_validation(first, qty_col, last, qty_col, {
                'validate': 'decimal', 'criteria': '>', 'value': 0,
                'error_title': 'Qty', 'error_message': 'Enter a quantity above 0, or leave it blank to skip the row.'})
            for col in date_cols & input_cols:
                sheet.data_validation(first, 1 + col, last, 1 + col, {
                    'validate': 'date', 'criteria': '>', 'value': datetime.date(1900, 1, 1),
                    'error_title': lot_header[col], 'error_message': 'Enter a date.'})
            row = last + 2  # a blank row between products
        sheet.freeze_panes(1, 0)
        sheet.set_column(0, 0, 18)
        sheet.set_column(1, 1, 40)
        sheet.set_column(2, 5, 18)
        workbook.close()
        Attachment = self.env['ir.attachment']
        # Only the last template of the upload is kept.
        Attachment.search([('res_model', '=', self._name), ('res_id', '=', self.id),
                           ('name', '=like', TEMPLATE_PREFIX + '%')]).unlink()
        attachment = Attachment.create({
            'name': '%s%s.xlsx' % (TEMPLATE_PREFIX, self.picking_id.name.replace('/', '-')),
            'datas': base64.b64encode(buffer.getvalue()),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {'type': 'ir.actions.act_url', 'url': f'/web/content/{attachment.id}?download=true', 'target': 'self'}


class IslLotUploadLine(models.Model):
    _name = 'isl.lot.upload.line'
    _description = 'Lot Upload Row'
    _order = 'upload_id, row_number, id'

    upload_id = fields.Many2one('isl.lot.upload', string="Upload", required=True, ondelete='cascade', index=True)
    upload_state = fields.Selection(related='upload_id.state', store=True, string="Upload Status")
    picking_id = fields.Many2one(related='upload_id.picking_id', store=True, string="Transfer")
    move_id = fields.Many2one('stock.move', string="Operation Line", ondelete='set null')
    row_number = fields.Integer(string="Template Row")
    product_id = fields.Many2one('product.product', string="Product")
    raw_product = fields.Char(string="Product in File")
    lot_name = fields.Char(string="Lot")
    lot_id = fields.Many2one('stock.lot', string="Existing Lot")
    raw_qty = fields.Char(string="Qty in File")
    quantity = fields.Float(string="Qty", digits='Product Unit')
    product_uom_id = fields.Many2one('uom.uom', compute='_compute_product_uom_id', string="Unit")
    mfg_date = fields.Date(string="Manufacturing Date")
    expiration_date = fields.Datetime(string="Expiration Date")
    status = fields.Selection([('valid', "Valid"), ('rejected', "Rejected")], required=True, default='rejected')
    reason = fields.Char(string="Rejection Reason")

    @api.depends('move_id.product_uom', 'product_id.uom_id')
    def _compute_product_uom_id(self):
        for line in self:
            line.product_uom_id = line.move_id.product_uom or line.product_id.uom_id


class IslLotUploadTemplateLine(models.Model):
    _name = 'isl.lot.upload.template.line'
    _description = 'Lot Upload Template Line'
    _order = 'upload_id, id'

    upload_id = fields.Many2one('isl.lot.upload', required=True, ondelete='cascade', index=True)
    product_id = fields.Many2one('product.product', string="Product", required=True, readonly=True)
    uom_id = fields.Many2one('uom.uom', string="UoM", readonly=True)
    demand_qty = fields.Float(string="Demand", digits='Product Unit', readonly=True)
    lot_count = fields.Integer(string="Lots", default=1)
