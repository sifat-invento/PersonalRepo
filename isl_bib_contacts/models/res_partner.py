from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # One role per partner; Sales / Purchase menus set it through the standard rank
    isl_partner_role = fields.Selection(
        [('customer', "Customer"), ('vendor', "Vendor")], string="Partner Type",
        compute='_compute_isl_partner_role', inverse='_inverse_isl_partner_role')

    # Identification and registration (customers and vendors)
    isl_customer_code = fields.Char(
        string="Customer Code", copy=False, readonly=True, index=True, tracking=True,
        help="Generated automatically (C + 6 digits) when the contact becomes a customer.")
    isl_vendor_code = fields.Char(
        string="Vendor Code", copy=False, readonly=True, index=True, tracking=True,
        help="Generated automatically (V + 6 digits) when the contact becomes a vendor.")
    isl_company_type_id = fields.Many2one(
        'isl.company.type', string="Type of Company", ondelete='restrict', tracking=True)
    isl_tin = fields.Char(string="TIN", copy=False, tracking=True)
    isl_trade_license_no = fields.Char(string="Trade License", copy=False, tracking=True)

    # Customer master (Sales BRD 5.1.2)
    isl_legacy_customer_code = fields.Char(string="Legacy Customer Code", copy=False, tracking=True)
    isl_customer_department_id = fields.Many2one(
        'hr.department', string="Customer Department", ondelete='restrict', index=True, tracking=True)
    isl_customer_group_id = fields.Many2one(
        'isl.customer.group', string="Customer Group", ondelete='restrict', index=True, tracking=True)
    isl_partner_group_id = fields.Many2one(
        'isl.partner.group', string="Partner Group", ondelete='restrict', index=True, tracking=True,
        help="Parent company / partner group of the customer.")
    # Copied from the Partner Group (automatic, like the address); the target system receives them with each invoice
    isl_track_bill_submission = fields.Boolean(
        string="Track Bill Submission", compute='_compute_isl_track_flags', store=True, readonly=False)
    isl_track_blocked = fields.Boolean(
        string="Track Blocked", compute='_compute_isl_track_flags', store=True, readonly=False)
    isl_po_required = fields.Boolean(
        string="Customer PO Required", tracking=True,
        help="Sales orders of this customer cannot be submitted without the Customer PO Reference "
             "(orders of tester items only are exempt).")
    isl_sale_tax_id = fields.Many2one(
        'account.tax', string="Applicable VAT %", company_dependent=True,
        domain="[('type_tax_use', '=', 'sale')]",
        help="Declared VAT applied automatically on this customer's Sales Order and Invoice lines.")
    isl_consignment_location_id = fields.Many2one(
        'stock.location', string="Consignment Location", ondelete='restrict',
        domain="[('usage', '=', 'internal')]",
        help="Stock location holding BIB stock placed at this consignment partner.")

    # Vendor master (Purchase BRD 5.1.2)
    isl_legacy_vendor_code = fields.Char(string="Legacy Vendor Code", copy=False, tracking=True)
    isl_vendor_type_id = fields.Many2one(
        'isl.vendor.type', string="Type of Vendor", ondelete='restrict', tracking=True)
    isl_vendor_department_ids = fields.Many2many(
        'hr.department', 'isl_partner_vendor_department_rel', 'partner_id', 'department_id', string="Department",
        help="BIB departments this vendor supplies, e.g. Operations & Logistics, HR & Admin.")
    isl_major_item = fields.Char(
        string="Major Item", help="Primary goods or services supplied, e.g. Internet, Carton, Car Rental.")

    _isl_customer_code_uniq = models.Constraint('UNIQUE(isl_customer_code)', "Customer Code must be unique.")
    _isl_vendor_code_uniq = models.Constraint('UNIQUE(isl_vendor_code)', "Vendor Code must be unique.")

    @api.depends('customer_rank', 'supplier_rank')
    def _compute_isl_partner_role(self):
        for partner in self:
            partner.isl_partner_role = (
                'customer' if partner.customer_rank else 'vendor' if partner.supplier_rank else False)

    def _inverse_isl_partner_role(self):
        for partner in self:
            partner.write({
                'customer_rank': max(partner.customer_rank, 1) if partner.isl_partner_role == 'customer' else 0,
                'supplier_rank': max(partner.supplier_rank, 1) if partner.isl_partner_role == 'vendor' else 0,
            })

    @api.depends('isl_partner_group_id.track_bill_submission', 'isl_partner_group_id.track_blocked')
    def _compute_isl_track_flags(self):
        for partner in self:
            partner.isl_track_bill_submission = partner.isl_partner_group_id.track_bill_submission
            partner.isl_track_blocked = partner.isl_partner_group_id.track_blocked

    @api.constrains('isl_track_bill_submission', 'isl_track_blocked')
    def _check_isl_one_track_option(self):
        both = self.filtered(lambda p: p.isl_track_bill_submission and p.isl_track_blocked)
        if both:
            raise ValidationError(self.env._(
                "A customer cannot track bill submission and blocked at the same time: %s",
                ", ".join(both.mapped('display_name'))))

    @api.constrains('customer_rank', 'supplier_rank')
    def _check_isl_single_role(self):
        both = self.filtered(lambda p: p.customer_rank and p.supplier_rank)
        if both:
            raise ValidationError(self.env._(
                "A partner is either a Customer or a Vendor, not both: %s", ", ".join(both.mapped('display_name'))))

    def _increase_rank(self, field, n=1):
        # Selling to a vendor / buying from a customer would make the partner both
        other = 'supplier_rank' if field == 'customer_rank' else 'customer_rank'
        wrong = self.filtered(lambda p: p[other])
        if wrong:
            raise UserError(self.env._(
                "%(partners)s is a %(role)s and cannot be used as a %(other_role)s.",
                partners=", ".join(wrong.mapped('display_name')),
                role=self.env._("Vendor") if other == 'supplier_rank' else self.env._("Customer"),
                other_role=self.env._("Customer") if field == 'customer_rank' else self.env._("Vendor")))
        return super()._increase_rank(field, n)

    @api.onchange('isl_partner_group_id')
    def _onchange_isl_partner_group_id(self):
        if self.isl_partner_group_id:
            self.update(self.isl_partner_group_id._isl_partner_values())

    @api.model_create_multi
    def create(self, vals_list):
        # Imports and other flows without the form: fill what was not given from the Partner Group
        for vals in vals_list:
            if vals.get('isl_partner_group_id') and not vals.get('parent_id'):
                group = self.env['isl.partner.group'].browse(vals['isl_partner_group_id'])
                for name, value in group._isl_partner_values().items():
                    vals.setdefault(name, value)
        partners = super().create(vals_list)
        partners._isl_assign_codes()
        # Customers need a Partner Group (vendors do not)
        partners.filtered('customer_rank')._isl_check_partner_group()
        return partners

    def write(self, vals):
        res = super().write(vals)
        if {'customer_rank', 'supplier_rank', 'parent_id'} & vals.keys():
            self._isl_assign_codes()
        if ('isl_partner_group_id' in vals and not vals['isl_partner_group_id']) or vals.get('customer_rank'):
            self.filtered('customer_rank')._isl_check_partner_group()
        return res

    def _isl_check_partner_group(self):
        if self.env.context.get('import_file'):
            return  # bulk Excel import may leave it empty; the form still requires it
        missing = self.filtered(lambda p: not p.parent_id and not p.isl_partner_group_id)
        if missing:
            raise ValidationError(self.env._(
                "Partner Group is mandatory. Set it on: %s", ", ".join(missing.mapped('display_name'))))

    def _isl_assign_codes(self):
        Sequence = self.env['ir.sequence'].sudo()
        for partner in self.filtered(lambda p: not p.parent_id):
            if partner.customer_rank > 0 and not partner.isl_customer_code:
                partner.isl_customer_code = Sequence.next_by_code('isl.customer.code')
            if partner.supplier_rank > 0 and not partner.isl_vendor_code:
                partner.isl_vendor_code = Sequence.next_by_code('isl.vendor.code')

    def _isl_missing_master_fields(self):
        """Mandatory customer / vendor master information (Sales and Purchase BRD 5.1.2) still empty."""
        self.ensure_one()
        missing = []
        if not self.street:
            missing.append(self.env._("Address"))
        if not self.child_ids.filtered(lambda c: c.type == 'contact'):
            missing.append(self.env._("Contact Person"))
        return missing
