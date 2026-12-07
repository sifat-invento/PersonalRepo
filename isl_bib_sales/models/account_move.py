from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL


# Verified customer invoices: header fields locked, only line quantities change (and lines are removed)
ISL_VERIFIED_LOCKED_FIELDS = {
    'partner_id', 'partner_shipping_id', 'invoice_date', 'invoice_date_due', 'invoice_payment_term_id',
    'journal_id', 'currency_id', 'fiscal_position_id', 'ref', 'payment_reference', 'invoice_origin',
    'invoice_user_id', 'team_id', 'partner_bank_id', 'invoice_incoterm_id', 'narration',
}


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'isl.mushok.mixin']

    _isl_mushok_report = 'isl_bib_sales.action_report_isl_mushok_63'

    # Customer invoice status bar: Draft -> Ready (number given, still a draft) -> Verified -> Posted.
    # Ready and Verified are drafts that already hold their sequence number, so everything Odoo does
    # with drafts (posting, cancelling) is unchanged. Verified only allows quantity changes.
    isl_invoice_status = fields.Selection(
        [('draft', "Draft"), ('ready', "Ready"), ('verified', "Verified"), ('posted', "Posted"), ('cancel', "Cancelled")],
        string="Invoice Status", compute='_compute_isl_invoice_status', store=True, index=True)
    isl_verified = fields.Boolean(string="Verified", copy=False, readonly=True)

    @api.depends('state', 'name', 'isl_verified')
    def _compute_isl_invoice_status(self):
        for move in self:
            if move.state == 'draft' and move.name and move.name != '/':
                move.isl_invoice_status = 'verified' if move.isl_verified else 'ready'
            else:
                move.isl_invoice_status = move.state

    # Same Status column as standard (Draft, Posted, Paid...) with the two extra customer invoice steps
    status_in_payment = fields.Selection(
        selection_add=[('ready', "Ready"), ('verified', "Verified")])

    @api.depends('isl_invoice_status')
    def _compute_status_in_payment(self):
        super()._compute_status_in_payment()
        for move in self:
            if move.move_type == 'out_invoice' and move.isl_invoice_status in ('ready', 'verified'):
                move.status_in_payment = move.isl_invoice_status

    def _field_to_sql(self, alias, fname, query=None):
        if fname == 'status_in_payment':
            return SQL(
                "CASE WHEN %(alias)s.move_type = 'out_invoice' AND %(alias)s.isl_invoice_status IN ('ready', 'verified') "
                "THEN %(alias)s.isl_invoice_status ELSE %(base)s END",
                alias=SQL.identifier(alias), base=super()._field_to_sql(alias, fname, query=query))
        return super()._field_to_sql(alias, fname, query=query)

    def action_isl_ready(self):
        """Submit: Draft -> Ready, only the invoice sequence number is generated."""
        for move in self:
            if move.move_type != 'out_invoice' or move.isl_invoice_status != 'draft':
                raise UserError(self.env._("Only draft customer invoices can be set to Ready."))
            if not move.invoice_date:
                # The number follows the invoice date, as when posting
                move.invoice_date = fields.Date.context_today(move)
                move.flush_recordset()
            move._set_next_sequence()
        return True

    def action_isl_verify(self):
        """Verify: Ready -> Verified, from now on only the quantities can be changed."""
        if any(move.move_type != 'out_invoice' or move.isl_invoice_status != 'ready' for move in self):
            raise UserError(self.env._("Only Ready customer invoices can be verified."))
        self.isl_verified = True
        return True

    def action_post(self):
        # Customer invoices are confirmed from Verified (Draft -> Submit -> Ready -> Verify -> Verified -> Confirm)
        if self.filtered(lambda m: m.move_type == 'out_invoice' and m.isl_invoice_status in ('draft', 'ready')):
            raise UserError(self.env._("Verify the invoice first: only Verified invoices can be confirmed."))
        return super(AccountMove, self.with_context(isl_skip_lock=True)).action_post()

    def button_draft(self):
        # Reset to draft gives a Ready invoice again: fully editable, to be verified again
        res = super().button_draft()
        self.filtered('isl_verified').isl_verified = False
        return res

    def write(self, vals):
        verified = self.browse()
        if not self.env.context.get('isl_skip_lock') and ISL_VERIFIED_LOCKED_FIELDS & vals.keys():
            verified = self.filtered(lambda m: m.isl_invoice_status == 'verified')
        before = {move: {f: move[f] for f in ISL_VERIFIED_LOCKED_FIELDS & vals.keys()} for move in verified}
        res = super().write(vals)
        for move, values in before.items():
            if any(move[f] != value for f, value in values.items()):
                raise UserError(self.env._(
                    "%s is Verified: only the quantities can be changed. Reset it to draft to change anything else.",
                    move.name))
        return res

    def _get_alerts(self):
        alerts = super()._get_alerts()
        if self.move_type != 'out_invoice' or self.state == 'cancel':
            return alerts
        # SAL-BR-037: the invoice follows the delivered quantity (orders that went on a trip)
        def num(value):
            return ('%.2f' % value).rstrip('0').rstrip('.')

        over = []
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product' and l.sale_line_ids):
            sale_line = line.sale_line_ids[:1]
            trip_deliveries = sale_line.order_id.picking_ids.filtered('isl_last_trip_id')
            recorded = trip_deliveries.filtered(lambda p: p.isl_delivery_status != 'pending')
            still_on_trip = trip_deliveries.filtered(
                lambda p: p.isl_delivery_status == 'pending' and p.state not in ('done', 'cancel')
                and p.batch_id.isl_trip_status in ('to_approve', 'scheduled', 'in_transit'))
            # only once the trip result is known (no stop of this order still waiting on a trip)
            if recorded and not still_on_trip and \
                    sale_line.product_uom_id.compare(sale_line.qty_invoiced, sale_line.qty_delivered) > 0:
                over.append(self.env._(
                    "%(product)s: invoiced %(invoiced)s, delivered %(delivered)s (%(order)s)",
                    product=sale_line.product_id.display_name, invoiced=num(sale_line.qty_invoiced),
                    delivered=num(sale_line.qty_delivered), order=sale_line.order_id.name))
        if over:
            alerts['isl_qty_above_delivered'] = {
                'level': 'warning',
                'message': self.env._("Invoiced quantity is above the delivered quantity: %s. "
                                      "Adjust the invoice to the delivered quantity before confirming it.", "; ".join(over)),
            }
        if self.isl_mushok_state == 'to_regenerate':
            alerts['isl_mushok_outdated'] = {
                'level': 'warning',
                'message': self.env._("The invoice changed after its Mushok 6.3 (%s) was generated: regenerate the Mushok.",
                                      self.isl_mushok_number or ''),
            }
        return alerts

    def action_isl_generate_mushok(self):
        # SAL-OP-002: a customer credit note gets Mushok 6.7 (own number series), an invoice Mushok 6.3
        refunds = self.filtered(lambda m: m.move_type == 'out_refund')
        if not refunds:
            return super().action_isl_generate_mushok()
        if refunds != self or any(move.state != 'posted' for move in self):
            raise UserError(self.env._("Mushok 6.7 is generated only from a posted customer credit note."))
        self._isl_issue_mushok('isl_mushok', 'isl.mushok.67')
        return self.env.ref('isl_bib_sales.action_report_isl_mushok_67').report_action(self)

    def _isl_mushok_67_values(self):
        """Display strings for the Mushok 6.7 print: per product, the supply on the credited invoice
        (Mushok 6.3) and the reduction of this credit note."""
        self.ensure_one()
        amount, qty = self._isl_mushok_amount, self._isl_mushok_qty
        values = self._isl_mushok_63_values()
        invoice = self.reversed_entry_id
        # Credit note reference from the reversal wizard: "Reversal of: <invoice>, <reason>"
        reason = (self.ref or '').split(invoice.name, 1)[1].lstrip(', ').strip()             if invoice and invoice.name in (self.ref or '') else ''
        issued = self.isl_mushok_issue_datetime and fields.Datetime.context_timestamp(self, self.isl_mushok_issue_datetime)
        lines = []
        totals = dict.fromkeys(('orig_value', 'orig_vat', 'value', 'vat'), 0.0)
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            origin = invoice.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.product_id == line.product_id)
            orig_value = sum(origin.mapped('price_subtotal'))
            orig_vat = sum(origin.mapped('price_total')) - orig_value
            vat = line.price_total - line.price_subtotal
            totals['orig_value'] += orig_value
            totals['orig_vat'] += orig_vat
            totals['value'] += line.price_subtotal
            totals['vat'] += vat
            lines.append({
                'invoice_number': invoice and (invoice.isl_mushok_number or invoice.name) or '',
                'invoice_date': invoice.invoice_date and invoice.invoice_date.strftime('%d-%m-%Y') or '',
                'name': line.product_id.name or line.name,
                'reason': reason,
                'orig_value': amount(orig_value) if origin else '',
                'orig_qty': qty(sum(origin.mapped('quantity'))) if origin else '',
                'orig_vat': amount(orig_vat) if origin else '',
                'value': amount(line.price_subtotal),
                'qty': qty(line.quantity),
                'vat': amount(vat),
            })
        values.update({
            'issue_date': issued and issued.strftime('%d-%m-%Y') or '',
            'issue_time': issued and issued.strftime('%I:%M %p') or '',
            'lines': lines,
            **{key: amount(total) for key, total in totals.items()},
        })
        return values

    def _isl_check_mushok_allowed(self):
        if any(move.move_type != 'out_invoice' or move.isl_invoice_status not in ('ready', 'verified', 'posted') for move in self):
            raise UserError(self.env._("Mushok 6.3 is generated only from a Ready, Verified or posted customer invoice."))

    def _isl_mushok_buyer(self):
        return self.commercial_partner_id

    def _isl_mushok_destination(self):
        return self.partner_shipping_id or self.partner_id

    def _isl_mushok_batch(self):
        self.ensure_one()
        pickings = self.invoice_line_ids.sale_line_ids.order_id.picking_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.batch_id)
        return pickings.sorted('id')[-1:].batch_id

    def _isl_mushok_lines(self):
        return [
            (line.product_id.name or line.name, line.product_uom_id.name or '', line.quantity,
             line.price_subtotal, line.price_total, line.tax_ids)
            for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        ]
