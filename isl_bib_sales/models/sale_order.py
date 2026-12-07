from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare

from .isl_mushok_mixin import MUSHOK_STATES

REQUISITION_STATES = [
    ('draft', "Draft"),
    ('in_review', "In Review"),
    ('requisition', "In Requisition"),
]
ACTIVITY_SUMMARIES = ("Margin review", "Requisition review")


class SaleOrder(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'isl.mushok.mixin']

    _isl_mushok_report = 'isl_bib_sales.action_report_isl_mushok_63_consignment'

    isl_order_type = fields.Selection(
        [('sale', "Sales Order"), ('consignment', "Consignment Order")],
        string="Order Type", required=True, default='sale', tracking=True, index=True)
    # SAL-BR-052 / SAL-OP-001: Mushok 6.5 (transfer challan) next to Mushok 6.3 until Finance picks one
    isl_mushok65_state = fields.Selection(
        MUSHOK_STATES, string="Mushok 6.5 Status", default='not_generated', copy=False, tracking=True)
    isl_mushok65_number = fields.Char(string="Mushok 6.5 Challan No.", copy=False, readonly=True, tracking=True)
    isl_mushok65_issue_datetime = fields.Datetime(
        string="Mushok 6.5 Issue Date & Time", copy=False, readonly=True, tracking=True)
    isl_mushok65_user_id = fields.Many2one('res.users', string="Mushok 6.5 Issued By", copy=False, readonly=True)
    isl_customer_department_id = fields.Many2one(
        related='partner_id.commercial_partner_id.isl_customer_department_id', string="Customer Department",
        store=True, index=True)
    isl_requisition_review = fields.Boolean(related='isl_customer_department_id.isl_requisition_review')
    isl_customer_group_id = fields.Many2one(
        related='partner_id.commercial_partner_id.isl_customer_group_id', string="Customer Group", store=True)
    isl_partner_group_id = fields.Many2one(
        related='partner_id.commercial_partner_id.isl_partner_group_id', string="Partner Group", store=True)

    # Requisition flow (Sales BRD 5.5, Inventory BRD 5.7)
    isl_req_state = fields.Selection(
        REQUISITION_STATES, string="Requisition Status", default='draft', required=True,
        copy=False, tracking=True, index=True)
    isl_po_attachment_ids = fields.Many2many(
        'ir.attachment', 'isl_sale_order_po_attachment_rel', 'order_id', 'attachment_id',
        string="Customer PO Attachment", copy=False,
        help="Customer PO file(s). Stored as normal attachments of the order (also visible in the chatter).")
    isl_rejection_note = fields.Text(string="Rejection Note", copy=False, readonly=True, tracking=True)

    @api.depends('partner_id', 'isl_order_type')
    def _compute_warehouse_id(self):
        super()._compute_warehouse_id()
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            # Sales Order to a customer holding a consignment location: sold from that location's warehouse
            warehouse = order._isl_consignment_source().warehouse_id
            if warehouse:
                order.warehouse_id = warehouse

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('isl_order_type') == 'consignment' and vals.get('name', self.env._("New")) == self.env._("New"):
                vals['name'] = self.env['ir.sequence'].with_company(vals.get('company_id')).next_by_code(
                    'isl.consignment.order') or self.env._("New")
        orders = super().create(vals_list)
        orders._isl_link_po_attachments()
        orders._isl_mark_customers()
        return orders

    def write(self, vals):
        res = super().write(vals)
        if 'isl_po_attachment_ids' in vals:
            self._isl_link_po_attachments()
        if 'partner_id' in vals:
            self._isl_mark_customers()
        return res

    def _isl_mark_customers(self):
        # A contact becomes a customer (and gets its Customer Code) with its first sales order,
        # not only with its first posted invoice as in standard Odoo.
        partners = self.partner_id.commercial_partner_id.filtered(lambda p: not p.customer_rank)
        if partners:
            partners._increase_rank('customer_rank')

    def _isl_link_po_attachments(self):
        # Files uploaded before the order was saved are not linked to it yet: attach them
        # to the order like any chatter attachment.
        for order in self:
            order.isl_po_attachment_ids.filtered(
                lambda a: a.res_model != 'sale.order' or a.res_id != order.id
            ).sudo().write({'res_model': 'sale.order', 'res_id': order.id})

    # ------------------------------------------------------------------
    # Requisition flow buttons
    # ------------------------------------------------------------------
    def action_isl_submit(self):
        """Draft -> In Review (NS margin review) or In Requisition (all other departments)."""
        for order in self:
            if order.state not in ('draft', 'sent') or order.isl_req_state != 'draft':
                raise UserError(self.env._("Only draft quotations can be submitted."))
            product_lines = order.order_line.filtered(lambda l: not l.display_type and l.product_id)
            if not product_lines:
                raise UserError(self.env._("Add at least one product to %s before submitting it.", order.name))
            order._isl_check_payment_term()
            order._isl_check_customer_po()
            order._isl_check_availability()
            for line in product_lines:
                line.with_context(isl_skip_lock=True).isl_requested_qty = line.product_uom_qty
            new_state = 'in_review' if order.isl_customer_department_id.isl_margin_review else 'requisition'
            order.write({'isl_req_state': new_state, 'isl_rejection_note': False})
            if new_state == 'in_review':
                order._isl_schedule_review('isl_bib_sales.group_isl_margin_approver', ACTIVITY_SUMMARIES[0])
            elif order._isl_needs_requisition_review():
                order._isl_schedule_review('isl_bib_sales.group_isl_sales_operations', ACTIVITY_SUMMARIES[1])
        return True

    def action_isl_approve_margin(self):
        """In Review -> In Requisition, by a Margin Approver."""
        if not self.env.user.has_group('isl_bib_sales.group_isl_margin_approver'):
            raise UserError(self.env._("Only a Margin Approver can approve the margin review."))
        for order in self:
            if order.isl_req_state != 'in_review' or order.state not in ('draft', 'sent'):
                raise UserError(self.env._("%s is not waiting for margin review.", order.name))
            order._isl_check_availability()
            order.isl_req_state = 'requisition'
            order._isl_close_review_activities()
            if order._isl_needs_requisition_review():
                order._isl_schedule_review('isl_bib_sales.group_isl_sales_operations', ACTIVITY_SUMMARIES[1])
        return True

    def action_isl_reject(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Reject %s", self.name),
            'res_model': 'isl.sale.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id},
        }

    def _isl_reject(self, note):
        for order in self:
            if order.isl_req_state == 'in_review':
                allowed = self.env.user.has_group('isl_bib_sales.group_isl_margin_approver')
            elif order.isl_req_state == 'requisition':
                allowed = self.env.user.has_group('isl_bib_sales.group_isl_sales_operations')
            else:
                raise UserError(self.env._("%s is not under review.", order.name))
            if not allowed:
                raise UserError(self.env._("You are not allowed to reject %s at this stage.", order.name))
            order.write({'isl_req_state': 'draft', 'isl_rejection_note': note})
            order._isl_close_review_activities()
            order.message_post(body=self.env._("Rejected: %s", note))

    def action_isl_reset_draft(self):
        """Pull a submitted order back to Draft; its requisitioned quantities are released."""
        for order in self:
            if order.state not in ('draft', 'sent') or order.isl_req_state == 'draft':
                raise UserError(self.env._("%s is not submitted.", order.name))
            order.isl_req_state = 'draft'
            order._isl_close_review_activities()
        return True

    def action_confirm(self):
        if not self.env.context.get('isl_skip_requisition'):
            for order in self:
                if order.isl_req_state != 'requisition':
                    raise UserError(self.env._(
                        "%s must be In Requisition before it can be confirmed. Use Submit first.", order.name))
            if any(order._isl_needs_requisition_review() for order in self) and not self.env.user.has_group('isl_bib_sales.group_isl_sales_operations'):
                raise UserError(self.env._("Only Sales Operations can confirm a requisition."))
            self._isl_check_stock_for_confirmation()
        for order in self:
            order._isl_check_payment_term()
        for order in self.filtered(lambda o: o.isl_order_type == 'consignment'):
            if not order.partner_id.commercial_partner_id.isl_consignment_location_id:
                raise UserError(self.env._(
                    "Set the Consignment Location on %s before confirming a consignment order.",
                    order.partner_id.commercial_partner_id.display_name))
        res = super().action_confirm()
        self.filtered(lambda o: o.isl_order_type == 'consignment')._isl_route_to_consignment_location()
        self._isl_close_review_activities()
        return res

    def _isl_needs_requisition_review(self):
        """Department setting: requisitions are confirmed by Sales Operations (default) or by the salesperson."""
        self.ensure_one()
        return not self.isl_customer_department_id or self.isl_requisition_review

    def _isl_check_payment_term(self):
        if not self.payment_term_id:
            raise UserError(self.env._("Set the Payment Terms of %s.", self.name))

    def _isl_check_customer_po(self):
        """Customers marked Customer PO Required need the Customer PO Reference, except for
        orders of tester items only (products whose Item Type is marked Tester)."""
        customer = self.partner_id.commercial_partner_id
        if not customer.isl_po_required or self.client_order_ref:
            return
        products = self.order_line.filtered(lambda l: not l.display_type and l.product_id).product_id
        if products and all(product.isl_item_type_id.isl_is_tester for product in products):
            return
        raise UserError(self.env._(
            "Enter the Customer PO Reference (under Customer): it is required for %s.", customer.display_name))

    @api.constrains('client_order_ref', 'state')
    def _isl_check_unique_customer_po(self):
        """The Customer PO Reference is unique over all sale orders that are not cancelled; case and
        leading/trailing spaces are ignored."""
        orders = self.filtered(lambda o: (o.client_order_ref or '').strip() and o.state != 'cancel')
        if not orders:
            return
        self.env['sale.order'].flush_model(['client_order_ref', 'state'])
        self.env.cr.execute("""
            SELECT a.id, b.name
              FROM sale_order a
              JOIN sale_order b ON lower(trim(b.client_order_ref)) = lower(trim(a.client_order_ref))
                               AND b.id != a.id AND b.state != 'cancel'
             WHERE a.id IN %s
        """, [tuple(orders.ids)])
        duplicates = dict(self.env.cr.fetchall())
        for order in orders.filtered(lambda o: o.id in duplicates):
            raise ValidationError(self.env._(
                "Customer PO Reference %(ref)s is already used on sale order %(other)s.",
                ref=order.client_order_ref.strip(), other=duplicates[order.id]))

    # ------------------------------------------------------------------
    # Mushok 6.3 / 6.5 of a consignment order
    # ------------------------------------------------------------------
    def _isl_check_mushok_allowed(self):
        if any(order.isl_order_type != 'consignment' or order.state != 'sale' for order in self):
            raise UserError(self.env._("Mushok 6.3 / 6.5 is generated here only for a confirmed consignment order."))

    def _isl_mushok_buyer(self):
        return self.partner_id.commercial_partner_id

    def _isl_mushok_destination(self):
        return self.partner_shipping_id or self.partner_id

    def _isl_mushok_batch(self):
        self.ensure_one()
        pickings = self.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing' and p.batch_id)
        return pickings.sorted('id')[-1:].batch_id

    def _isl_mushok_lines(self):
        return [
            (line.product_id.name or line.name, line.product_uom_id.name or '', line.product_uom_qty,
             line.price_subtotal, line.price_total, line.tax_ids)
            for line in self.order_line.filtered(lambda l: not l.display_type and l.product_id)
        ]

    def action_isl_generate_mushok_65(self):
        self._isl_check_mushok_allowed()
        self._isl_issue_mushok('isl_mushok65', 'isl.mushok.65')
        return self.env.ref('isl_bib_sales.action_report_isl_mushok_65').report_action(self)

    def _isl_mushok_65_values(self):
        """Display strings for the Mushok 6.5 print: the warehouse sends, the partner's consignment
        location receives."""
        values = self._isl_mushok_63_values()
        partner = self._isl_mushok_buyer()
        location = partner.isl_consignment_location_id
        issued = self.isl_mushok65_issue_datetime and fields.Datetime.context_timestamp(self, self.isl_mushok65_issue_datetime)
        signatory = self.isl_mushok65_user_id or self.env.user
        values.update({
            'number': self.isl_mushok65_number or self.name or '',
            'signatory_name': signatory.name or '',
            'signatory_designation': signatory.partner_id.function or '',
            'sender_name': self.warehouse_id.name or '',
            'sender_address': self._isl_mushok_address(self.warehouse_id.partner_id),
            'receiver_name': ' - '.join(filter(None, [partner.name, location.name])),
            'receiver_address': values['destination'],
            'issue_date': issued and issued.strftime('%d-%m-%Y') or '',
            'issue_time': issued and issued.strftime('%I:%M %p') or '',
        })
        return values

    def action_isl_print_consignment_invoice(self):
        return self.env.ref('isl_bib_sales.action_report_isl_consignment_invoice').report_action(self)

    def _isl_route_to_consignment_location(self):
        """SAL-BR-026/028, ACC-BR-034: consignment goods go to the partner's consignment location,
        an internal location, so they stay BIB stock (no sale, no invoice) until the partner reports sales.
        New moves are redirected on creation (see stock.move); this fixes moves already created."""
        for order in self:
            location = order.partner_id.commercial_partner_id.isl_consignment_location_id
            moves = order.order_line.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
            to_customer = moves.filtered(lambda m: m.location_dest_id.usage == 'customer')
            to_customer.picking_id.write({'location_dest_id': location.id})
            to_customer.write({'location_dest_id': location.id, 'location_final_id': location.id})
            to_customer.move_line_ids.write({'location_dest_id': location.id})
            (moves - to_customer).filtered(lambda m: m.location_final_id.usage == 'customer').write(
                {'location_final_id': location.id})

    def action_draft(self):
        res = super().action_draft()
        self.filtered(lambda o: o.state == 'draft').write({'isl_req_state': 'draft'})
        return res

    def _isl_consignment_source(self):
        """Sales Order (not a Consignment Order) to a customer holding a consignment location:
        goods are sold from that location."""
        self.ensure_one()
        if self.isl_order_type != 'sale':
            return self.env['stock.location']
        return self.partner_id.commercial_partner_id.isl_consignment_location_id

    def _isl_stock_scope(self):
        """(key, product context) of the stock this order is fulfilled from."""
        self.ensure_one()
        location = self._isl_consignment_source()
        if location:
            return ('location', location.id), {'location': location.id}
        return ('warehouse', self.warehouse_id.id), {'warehouse_id': self.warehouse_id.id}

    def _isl_stock_source_name(self):
        self.ensure_one()
        return (self._isl_consignment_source() or self.warehouse_id).display_name

    def _isl_check_availability(self):
        """An order can only leave Draft (and pass margin review) when every product is available:
        free to use in its warehouse minus what other orders already requisitioned."""
        self.ensure_one()
        needed = defaultdict(float)
        for line in self.order_line.filtered(lambda l: not l.display_type and l.product_id.is_storable):
            needed[line.product_id] += line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id)
        if not needed:
            return
        products = self.env['product.product'].union(*needed)
        requisitioned = self.env['sale.order.line']._isl_requisitioned_by_order(products)
        scope, ctx = self._isl_stock_scope()
        short = []
        for product, qty in needed.items():
            free = product.with_context(**ctx).free_qty
            others = sum(q for (product_id, line_scope, order_id), q in requisitioned.items()
                         if product_id == product.id and line_scope == scope and order_id != self.id)
            available = free - others
            if float_compare(available, qty, precision_rounding=product.uom_id.rounding) < 0:
                short.append(self.env._("%(product)s: needed %(needed)s, available %(available)s",
                                        product=product.display_name, needed=qty, available=max(available, 0)))
        if short:
            raise UserError(self.env._(
                "%(order)s cannot move forward until stock is available in %(warehouse)s:\n%(lines)s",
                order=self.name, warehouse=self._isl_stock_source_name(), lines="\n".join(short)))

    def _isl_check_stock_for_confirmation(self):
        """Partial delivery is not practiced: the full accepted quantity must be free to use."""
        for order in self:
            needed = defaultdict(float)
            for line in order.order_line.filtered(lambda l: not l.display_type and l.product_id.is_storable):
                needed[line.product_id] += line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id)
            short = []
            ctx = order._isl_stock_scope()[1]
            for product, qty in needed.items():
                free = product.with_context(**ctx).free_qty
                if float_compare(free, qty, precision_rounding=product.uom_id.rounding) < 0:
                    short.append(self.env._("%(product)s (needed %(needed)s, free %(free)s)",
                                            product=product.display_name, needed=qty, free=free))
            if short:
                raise UserError(self.env._(
                    "Not enough free stock in %(warehouse)s to confirm %(order)s:\n%(lines)s",
                    warehouse=order._isl_stock_source_name(), order=order.name, lines="\n".join(short)))

    def _isl_schedule_review(self, group_xmlid, summary):
        group = self.env.ref(group_xmlid, raise_if_not_found=False)
        for user in (group.user_ids if group else self.env['res.users']):
            self.activity_schedule('mail.mail_activity_data_todo', user_id=user.id, summary=self.env._(summary))

    def _isl_close_review_activities(self):
        summaries = {self.env._(s) for s in ACTIVITY_SUMMARIES}
        self.activity_ids.filtered(lambda a: a.summary in summaries).unlink()
