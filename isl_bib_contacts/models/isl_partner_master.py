import re

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain


class IslVendorMasterMixin(models.AbstractModel):
    """Common shape of the small contact classification masters."""
    _name = 'isl.vendor.master.mixin'
    _description = "Contact Master Value"
    _order = 'name'
    # res.partner field that references the master; deletion is blocked while it is used
    _isl_partner_field = None

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_referenced(self):
        Partner = self.env['res.partner'].with_context(active_test=False)
        for rec in self:
            if Partner.search_count([(self._isl_partner_field, 'in', rec.ids)], limit=1):
                raise UserError(self.env._("%s is used on contacts. Archive it instead.", rec.display_name))


class IslCompanyType(models.Model):
    _name = 'isl.company.type'
    _inherit = 'isl.vendor.master.mixin'
    _description = "Type of Company"
    _isl_partner_field = 'isl_company_type_id'

    _name_uniq = models.Constraint('UNIQUE(name)', "This Type of Company already exists.")


class IslVendorType(models.Model):
    _name = 'isl.vendor.type'
    _inherit = 'isl.vendor.master.mixin'
    _description = "Type of Vendor"
    _isl_partner_field = 'isl_vendor_type_id'

    _name_uniq = models.Constraint('UNIQUE(name)', "This Type of Vendor already exists.")


class IslCustomerGroup(models.Model):
    """Business segment of a customer (Wholesale, Retail, Corporate, E-Commerce)."""
    _name = 'isl.customer.group'
    _inherit = 'isl.vendor.master.mixin'
    _description = "Customer Group"
    _isl_partner_field = 'isl_customer_group_id'

    _name_uniq = models.Constraint('UNIQUE(name)', "This Customer Group already exists.")


class IslPartnerGroup(models.Model):
    """Parent company / partner group that several customers belong to."""
    _name = 'isl.partner.group'
    _inherit = 'isl.vendor.master.mixin'
    _description = "Partner Group"
    _isl_partner_field = 'isl_partner_group_id'

    code = fields.Char()
    # Address, copied to the customer's address when the group is selected
    street = fields.Char()
    street2 = fields.Char()
    zip = fields.Char()
    city = fields.Char()
    state_id = fields.Many2one('res.country.state', string="State", ondelete='restrict',
                               domain="[('country_id', '=?', country_id)]")
    country_id = fields.Many2one('res.country', string="Country", ondelete='restrict')
    sale_tax_id = fields.Many2one(
        'account.tax', string="VAT %", ondelete='restrict',
        domain="[('type_tax_use', '=', 'sale')]")
    bin = fields.Char(string="BIN")
    # Copied to every customer of the group (see res.partner); sent to the target system with each invoice
    track_bill_submission = fields.Boolean(string="Track Bill Submission")
    track_blocked = fields.Boolean(string="Track Blocked")

    _code_uniq = models.Constraint('UNIQUE(code)', "This Partner Group Code already exists.")
    _rec_names_search = ['name', 'code']

    @api.depends('name', 'code')
    @api.depends_context('formatted_display_name')
    def _compute_display_name(self):
        # "[code] name" like the product selector; the web dropdown splits it into name + grey code column
        for group in self:
            code = (group.code or '').strip()
            if not code or not group.name:
                group.display_name = group.name
            elif self.env.context.get('formatted_display_name'):
                group.display_name = f"{group.name}\t--{code}--"
            else:
                group.display_name = f"[{code}] {group.name}"

    @api.model
    def name_search(self, name='', domain=None, operator='ilike', limit=100):
        # Same as the product selector: the exported "[code] name" text finds the group again on import
        result = super().name_search(name, domain, operator, limit)
        if not result and name and operator in ('=', 'ilike', '=ilike', 'like', '=like'):
            match = re.match(r'\s*\[(.+?)\]', name)
            if match:
                groups = self.search_fetch(
                    Domain(domain or Domain.TRUE) & Domain('code', '=', match.group(1).strip()),
                    ['display_name'], limit=limit)
                result = [(group.id, group.display_name) for group in groups]
        return result

    @api.constrains('name', 'code')
    def _check_name_without_code(self):
        # Same name is allowed when the codes differ; without a code nothing tells two groups apart
        for group in self.filtered(lambda g: g.name and not g.code):
            duplicate = self.with_context(active_test=False).search_count([
                ('id', '!=', group.id), ('code', '=', False), ('name', '=', group.name)])
            if duplicate:
                raise ValidationError(self.env._(
                    "A Partner Group named \"%s\" without a code already exists.", group.name))

    @api.constrains('sale_tax_id')
    def _check_sale_tax_type(self):
        # Enforced on the server so imports and API writes are checked too (the field domain is UI-only)
        wrong = self.filtered(lambda g: g.sale_tax_id and g.sale_tax_id.type_tax_use != 'sale')
        if wrong:
            raise ValidationError(self.env._(
                "VAT %% of Partner Group must be a sale tax: %s", ", ".join(wrong.mapped('display_name'))))

    @api.constrains('track_bill_submission', 'track_blocked')
    def _check_one_track_option(self):
        for group in self:
            if group.track_bill_submission and group.track_blocked:
                raise ValidationError(self.env._(
                    "A Partner Group cannot track bill submission and blocked at the same time."))

    @api.onchange('state_id')
    def _onchange_state_id(self):
        if self.state_id:
            self.country_id = self.state_id.country_id

    def _isl_partner_values(self):
        """Customer information filled from the group (empty group values are not copied)."""
        self.ensure_one()
        values = {
            'street': self.street, 'street2': self.street2, 'zip': self.zip, 'city': self.city,
            'state_id': self.state_id.id, 'country_id': self.country_id.id,
            'vat': self.bin, 'isl_sale_tax_id': self.sale_tax_id.id,
        }
        return {name: value for name, value in values.items() if value}
