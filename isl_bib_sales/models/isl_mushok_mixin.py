from odoo import fields, models
from odoo.tools import float_is_zero

MUSHOK_STATES = [
    ('not_generated', "Not Generated"), ('generated', "Generated"), ('regenerated', "Regenerated"),
    ('to_regenerate', "Needs Regeneration"),
]


class IslMushokMixin(models.AbstractModel):
    """NBR Mushok challan: 6.3 of a customer invoice or consignment order, 6.7 of a customer credit note."""
    _name = 'isl.mushok.mixin'
    _description = "Mushok 6.3 Challan"

    # Sales BRD 5.11 (SAL-FR-025)
    isl_mushok_state = fields.Selection(
        MUSHOK_STATES, string="Mushok Status", default='not_generated', copy=False, tracking=True)
    isl_mushok_number = fields.Char(string="Mushok Challan No.", copy=False, readonly=True, tracking=True)
    isl_mushok_issue_datetime = fields.Datetime(string="Mushok Issue Date & Time", copy=False, readonly=True, tracking=True)
    isl_mushok_user_id = fields.Many2one('res.users', string="Mushok Issued By", copy=False, readonly=True)

    # Report printed by action_isl_generate_mushok
    _isl_mushok_report = None

    def _isl_check_mushok_allowed(self):
        raise NotImplementedError()

    def _isl_mushok_buyer(self):
        raise NotImplementedError()

    def _isl_mushok_destination(self):
        raise NotImplementedError()

    def _isl_mushok_batch(self):
        """Delivery trip (batch transfer) carrying the goods: vehicle details for the challan."""
        raise NotImplementedError()

    def _isl_mushok_lines(self):
        """[(name, uom, qty, untaxed amount, total amount, taxes)] of the products on the challan."""
        raise NotImplementedError()

    def _isl_issue_mushok(self, prefix, sequence_code):
        """Stamp the challan fields <prefix>_state/_number/_issue_datetime/_user_id; the number is kept
        on regeneration."""
        for record in self:
            regenerate = record[prefix + '_state'] != 'not_generated'
            vals = {
                prefix + '_state': 'regenerated' if regenerate else 'generated',
                prefix + '_issue_datetime': fields.Datetime.now(),
                prefix + '_user_id': self.env.user.id,
            }
            if not record[prefix + '_number']:
                vals[prefix + '_number'] = self.env['ir.sequence'].next_by_code(sequence_code)
            record.write(vals)

    def action_isl_generate_mushok(self):
        self._isl_check_mushok_allowed()
        self._isl_issue_mushok('isl_mushok', 'isl.mushok.63')
        return self.env.ref(self._isl_mushok_report).report_action(self)

    def _isl_mushok_address(self, partner):
        city = ' '.join(filter(None, [partner.city, partner.zip]))
        return ', '.join(filter(None, [partner.street, partner.street2, city,
                                       partner.state_id.name, partner.country_id.name]))

    def _isl_mushok_amount(self, value):
        return 'TK {:,.2f}'.format(value)

    def _isl_mushok_qty(self, qty):
        return '{:,.0f}'.format(qty) if float(qty).is_integer() else '{:,.2f}'.format(qty)

    def _isl_mushok_63_values(self):
        """Display strings for the Mushok 6.3 print."""
        self.ensure_one()

        address = self._isl_mushok_address

        amount = self._isl_mushok_amount
        def rate(taxes):
            return '{:.1f}%'.format(sum(taxes.filtered(lambda t: t.amount_type == 'percent').mapped('amount')))

        buyer = self._isl_mushok_buyer()
        trip = self._isl_mushok_batch()
        issued = self.isl_mushok_issue_datetime
        signatory = self.isl_mushok_user_id or self.env.user

        lines = []
        rates = set()
        subtotal = total = 0.0
        for name, uom, qty, line_subtotal, line_total, taxes in self._isl_mushok_lines():
            line_rate = rate(taxes)
            rates.add(line_rate)
            subtotal += line_subtotal
            total += line_total
            lines.append({
                'name': name,
                'uom': uom,
                'qty': self._isl_mushok_qty(qty),
                'price_unit': amount(0.0 if float_is_zero(qty, precision_digits=6) else line_subtotal / qty),
                'subtotal': amount(line_subtotal),
                'vat_rate': line_rate,
                'vat': amount(line_total - line_subtotal),
                'total': amount(line_total),
            })
        return {
            'company_name': self.company_id.name or '',
            'company_bin': self.company_id.vat or '',
            'company_address': address(self.company_id.partner_id),
            # Buyer name is the customer's Partner Group (parent company) on the challan
            'buyer_name': buyer.isl_partner_group_id.name or buyer.name or '',
            'buyer_bin': buyer.vat or '',
            'buyer_address': address(buyer),
            'number': self.isl_mushok_number or self.name or '',
            'issue_date': issued and fields.Datetime.context_timestamp(self, issued).strftime('%d-%m-%Y %I:%M %p') or '',
            'destination': address(self._isl_mushok_destination()),
            'vehicle': trip and ' '.join(filter(None, [
                trip.vehicle_category_id.name, trip.vehicle_id.license_plate or trip.vehicle_id.name])) or '',
            'lines': lines,
            'subtotal': amount(subtotal),
            'vat_rate': rates.pop() if len(rates) == 1 else '',
            'vat': amount(total - subtotal),
            'total': amount(total),
            'signatory_name': signatory.name or '',
            'signatory_designation': signatory.partner_id.function or '',
        }
