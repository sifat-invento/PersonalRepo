import json
import logging

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape

from .dynamic_approval_rule import RECORD_METHODS, SKIP_RECORD_MARKER

_logger = logging.getLogger(__name__)


class DynamicApprovalRequest(models.Model):
    _name = 'dynamic.approval.request'
    _description = 'Dynamic Approval Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(required=True, readonly=True)
    rule_id = fields.Many2one('dynamic.approval.rule', required=True, ondelete='restrict',
                              readonly=True, index=True)
    res_model = fields.Char(string='Document Model', required=True, readonly=True, index=True)
    res_id = fields.Many2oneReference(string='Document ID', model_field='res_model',
                                      required=True, readonly=True, index=True)
    res_name = fields.Char(string='Document', readonly=True)
    model_id = fields.Many2one(related='rule_id.model_id', store=True)
    method_name = fields.Char(required=True, readonly=True)
    button_label = fields.Char(string='Action', readonly=True)
    requested_by = fields.Many2one('res.users', required=True, readonly=True,
                                   default=lambda self: self.env.user, index=True)
    request_date = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    state = fields.Selection([
        ('pending', 'Waiting Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('done', 'Done'),
        ('cancel', 'Cancelled'),
    ], required=True, default='pending', readonly=True, tracking=True, index=True)
    line_ids = fields.One2many('dynamic.approval.request.line', 'request_id',
                               string='Approval Levels', readonly=True)
    current_line_id = fields.Many2one('dynamic.approval.request.line',
                                      compute='_compute_current_line', store=True)
    current_approver_ids = fields.Many2many(
        'res.users', 'dynamic_approval_request_current_user_rel', 'request_id', 'user_id',
        string='Waiting For', compute='_compute_current_line', store=True)
    reject_reason = fields.Text(readonly=True)
    amount = fields.Float(string='Document Amount', readonly=True,
                          help='Document amount when approval was requested.')
    pending_values = fields.Text(readonly=True,
                                 help='Field changes applied to the document once approved.')
    change_summary = fields.Html(string='Requested Changes', compute='_compute_change_summary',
                                 sanitize=False)
    company_id = fields.Many2one('res.company', readonly=True,
                                 default=lambda self: self.env.company)
    can_approve = fields.Boolean(compute='_compute_can_approve')

    @api.depends('pending_values', 'res_model', 'res_id')
    def _compute_change_summary(self):
        for request in self:
            values = json.loads(request.pending_values) if request.pending_values else {}
            record = request._get_document() if values else None
            if not record:
                request.change_summary = False
                continue
            rows = []
            for fname, value in values.items():
                field = record._fields.get(fname)
                if not field:
                    continue
                if field.type in ('one2many', 'many2many'):
                    new = self.env._('lines changed')
                else:
                    new = field.convert_to_display_name(
                        field.convert_to_record(field.convert_to_cache(value, record), record),
                        record)
                old = '' if field.type in ('one2many', 'many2many') else \
                    field.convert_to_display_name(record.sudo()[fname], record)
                rows.append(f'<tr><td>{html_escape(field._description_string(self.env))}</td>'
                            f'<td>{html_escape(old or "")}</td><td>{html_escape(new or "")}</td></tr>')
            request.change_summary = (
                '<table class="table table-sm"><thead><tr>'
                f'<th>{html_escape(self.env._("Field"))}</th>'
                f'<th>{html_escape(self.env._("Current"))}</th>'
                f'<th>{html_escape(self.env._("Requested"))}</th>'
                '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table>') if rows else False

    @api.depends('line_ids.state', 'line_ids.approver_ids', 'state')
    def _compute_current_line(self):
        for request in self:
            line = request.line_ids.filtered(lambda l: l.state == 'pending')[:1] \
                if request.state == 'pending' else request.line_ids.browse()
            request.current_line_id = line
            request.current_approver_ids = line.approver_ids

    @api.depends_context('uid')
    @api.depends('current_approver_ids', 'state')
    def _compute_can_approve(self):
        for request in self:
            request.can_approve = request.state == 'pending' \
                and self.env.user in request.current_approver_ids

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        for request in requests:
            request._history_log_requested()
        return requests

    def write(self, vals):
        old_states = {request.id: request.state for request in self} if 'state' in vals else {}
        res = super().write(vals)
        for request in self:
            old, new = old_states.get(request.id), request.state
            if old is not None and old != new and new in ('cancel', 'done'):
                request._history_log(
                    self.env._('Approval Cancelled') if new == 'cancel'
                    else self.env._('Done: %s', request.button_label),
                    old=request._state_label(old), new=request._state_label(new))
        return res

    # ------------------------------------------------------------------
    # Creation and level progression
    # ------------------------------------------------------------------

    @api.model
    def _create_for(self, record, rule, method, changes=None):
        label = rule.button_label or method
        request = self.sudo().create({
            'name': f'{rule.name}: {record.display_name}',
            'rule_id': rule.id,
            'res_model': record._name,
            'res_id': record.id,
            'res_name': record.display_name,
            'method_name': method,
            'button_label': label,
            'requested_by': self.env.user.id,
            'amount': rule._get_document_amount(record),
            'pending_values': json.dumps(changes, default=str) if changes else False,
            'company_id': (record.company_id.id if 'company_id' in record._fields
                           and record._fields['company_id'].type == 'many2one'
                           and record.company_id else self.env.company.id),
            'line_ids': [Command.create({
                'sequence': index,
                'level_id': level.id,
                'name': level.name,
            }) for index, level in enumerate(rule.level_ids)],
        })
        request._post_on_document(self.env._(
            'Approval requested by %(user)s for "%(action)s".',
            user=self.env.user.name, action=label))
        request._activate_next_level()
        return request

    def _activate_next_level(self):
        self.ensure_one()
        line = self.line_ids.filtered(lambda l: l.state == 'waiting')[:1]
        if not line:
            self._set_approved()
            return
        approvers = line.level_id._get_approvers(self.requested_by) if line.level_id \
            else line.approver_ids
        approvers |= self.env['dynamic.approval.delegation']._get_delegates(
            approvers, self.rule_id, self.amount)
        if not self.rule_id.allow_self_approval:
            approvers -= self.requested_by
        if not approvers:
            raise UserError(self.env._(
                'Nobody can approve level "%(level)s" of rule "%(rule)s". Ask an '
                'administrator to set its approvers.',
                level=line.name, rule=self.rule_id.name))
        line.write({'state': 'pending', 'approver_ids': [Command.set(approvers.ids)]})
        for user in approvers:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=self.env._('Approve: %s', self.button_label),
                note=self.env._('%(document)s - level %(level)s, requested by %(user)s',
                                document=self.res_name, level=line.name,
                                user=self.requested_by.name))

    def _set_approved(self):
        self.ensure_one()
        self.state = 'approved'
        self.activity_unlink(['mail.mail_activity_data_todo'])
        self.message_post(
            body=self.env._('All levels approved. %(user)s can now run "%(action)s".',
                            user=self.requested_by.name, action=self.button_label),
            partner_ids=self.requested_by.partner_id.ids,
            subtype_xmlid='mail.mt_comment')
        self._post_on_document(self.env._('Fully approved for "%s".', self.button_label))
        if self.method_name in RECORD_METHODS.values():
            self._apply_record_approval()
        elif self.rule_id.auto_execute:
            self._execute_document()

    def _apply_record_approval(self):
        """Activate the approved new record, or write the approved changes on behalf of the
        requester. A failure keeps the request approved and is reported on it."""
        self.ensure_one()
        record = self._get_document()
        if not record:
            return
        try:
            with self.env.cr.savepoint():
                if self.method_name == RECORD_METHODS['create']:
                    record.sudo().with_context(**{SKIP_RECORD_MARKER: True}).active = True
                else:
                    record.with_user(self.requested_by).with_context(
                        **{SKIP_RECORD_MARKER: True}).write(json.loads(self.pending_values or '{}'))
        except Exception as e:  # noqa: BLE001
            _logger.info('Applying approval %s failed', self.id, exc_info=True)
            self.message_post(body=self.env._(
                'Could not apply the approval to %(document)s: %(error)s',
                document=self.res_name, error=e))
            return
        self._mark_done()

    def _execute_document(self):
        """Run the approved button on behalf of the requester. A failure must not undo
        the approval: the requester can still run the button by hand."""
        self.ensure_one()
        record = self._get_document().with_user(self.requested_by)
        try:
            with self.env.cr.savepoint():
                result = getattr(record, self.method_name)()
        except Exception as e:  # noqa: BLE001
            _logger.info('Automatic run of %s on %s failed', self.method_name, record,
                         exc_info=True)
            self.message_post(body=self.env._(
                'Could not run "%(action)s" automatically: %(error)s. The requester can '
                'run it from the document.', action=self.button_label, error=e))
            return
        if isinstance(result, dict) and result.get('type') in (
                'ir.actions.act_window', 'ir.actions.client'):
            # The button opened a wizard: the requester has to finish it by hand.
            return
        self._mark_done()

    def _mark_done(self):
        self.filtered(lambda r: r.state == 'approved').sudo().write({'state': 'done'})

    # ------------------------------------------------------------------
    # User actions
    # ------------------------------------------------------------------

    def _check_can_approve(self):
        for request in self:
            if request.state != 'pending':
                raise UserError(self.env._('%s is not waiting for approval.', request.name))
            if self.env.user not in request.current_approver_ids:
                raise UserError(self.env._(
                    'You are not an approver of the current level of %s.', request.name))

    def action_approve(self, note=False):
        self._check_can_approve()
        for request in self.sudo():
            line = request.current_line_id
            line.write({'state': 'approved', 'user_id': self.env.uid,
                        'date': fields.Datetime.now(), 'note': note})
            request.activity_unlink(['mail.mail_activity_data_todo'])
            request.message_post(body=self.env._(
                'Level %(level)s approved by %(user)s.', level=line.name,
                user=self.env.user.name))
            request._post_on_document(self.env._(
                '"%(action)s" approved by %(user)s (level %(level)s).',
                action=request.button_label, user=self.env.user.name, level=line.name))
            request._activate_next_level()
        return True

    def action_reject(self, reason=False):
        self._check_can_approve()
        for request in self.sudo():
            line = request.current_line_id
            line.write({'state': 'rejected', 'user_id': self.env.uid,
                        'date': fields.Datetime.now(), 'note': reason})
            request.write({'state': 'rejected', 'reject_reason': reason})
            request.activity_unlink(['mail.mail_activity_data_todo'])
            body = self.env._('Rejected by %(user)s (level %(level)s).',
                              user=self.env.user.name, level=line.name)
            if reason:
                body += f' {reason}'
            request.message_post(body=body, partner_ids=request.requested_by.partner_id.ids,
                                 subtype_xmlid='mail.mt_comment')
            request._post_on_document(self.env._('"%s" rejected. ', request.button_label)
                                      + body)
        return True

    def action_open_reject_wizard(self):
        self._check_can_approve()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Reject'),
            'res_model': 'dynamic.approval.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_ids': self.ids},
        }

    def action_cancel(self):
        for request in self:
            if request.state not in ('pending', 'approved'):
                raise UserError(self.env._('Only open requests can be cancelled.'))
            if request.requested_by != self.env.user and not self.env.user.has_group(
                    'dynamic_approval_state.group_dynamic_approval_manager'):
                raise UserError(self.env._(
                    'Only the requester or an approval manager can cancel a request.'))
        self.sudo().write({'state': 'cancel'})
        self.sudo().activity_unlink(['mail.mail_activity_data_todo'])
        return True

    def action_open_document(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
        }

    # ------------------------------------------------------------------
    # Called from the approved documents
    # ------------------------------------------------------------------

    @api.model
    def _get_document_requests(self, records):
        return self.sudo().search([('res_model', '=', records._name),
                                   ('res_id', 'in', records.ids),
                                   ('state', '=', 'pending')])

    @api.model
    def action_approve_documents(self, records):
        requests = self._get_document_requests(records).filtered('can_approve')
        if not requests:
            raise UserError(self.env._('There is nothing for you to approve here.'))
        requests.with_user(self.env.user).action_approve()
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}

    @api.model
    def action_reject_documents(self, records):
        requests = self._get_document_requests(records).filtered('can_approve')
        if not requests:
            raise UserError(self.env._('There is nothing for you to reject here.'))
        return requests.with_user(self.env.user).action_open_reject_wizard()

    @api.model
    def get_document_approval_value(self, record, key):
        """Value of the approval fields added to the approved models."""
        if not record.id:
            return False
        if key == 'history':
            return self.env['dynamic.approval.request.line'].sudo().search([
                ('request_id.res_model', '=', record._name),
                ('request_id.res_id', '=', record.id),
            ])
        request = self.sudo().search([('res_model', '=', record._name),
                                      ('res_id', '=', record.id),
                                      ('state', '!=', 'cancel')], order='id desc', limit=1)
        if key == 'state':
            return request.state if request.state in ('pending', 'approved', 'rejected') \
                else False
        if key == 'can_approve':
            return request.state == 'pending' and self.env.user in request.current_approver_ids
        if key == 'steps':
            return self._get_document_steps(record, request)
        if request.state == 'pending':
            line = request.current_line_id
            return self.env._(
                '"%(action)s" is waiting for approval - level %(level)s (%(step)s/%(total)s): '
                '%(users)s', action=request.button_label, level=line.name,
                step=request.line_ids.ids.index(line.id) + 1, total=len(request.line_ids),
                users=', '.join(line.approver_ids.mapped('name')))
        if request.state == 'approved':
            return self.env._('Approved. Click "%s" again to continue.', request.button_label)
        if request.state == 'rejected':
            line = request.line_ids.filtered(lambda l: l.state == 'rejected')[:1]
            return self.env._('"%(action)s" rejected by %(user)s%(reason)s',
                              action=request.button_label, user=line.user_id.name,
                              reason=f': {request.reject_reason}' if request.reject_reason
                              else '')
        return False

    @api.model
    def _get_document_steps(self, record, request):
        """JSON list of the approval levels of ``record`` for the status bar widget:
        the levels of its last request, or of the rule that would apply to it."""
        steps = []
        if request:
            for line in request.line_ids:
                if line.state in ('approved', 'rejected'):
                    title = self.env._('%(state)s by %(user)s on %(date)s',
                                       state=dict(line._fields['state']._description_selection(
                                           self.env))[line.state],
                                       user=line.user_id.name,
                                       date=fields.Datetime.to_string(line.date)[:16])
                else:
                    approvers = line.approver_ids or (line.level_id._get_approvers()
                                                      if line.level_id else line.approver_ids)
                    title = self.env._('Approvers: %s', ', '.join(approvers.mapped('name')))
                steps.append({'name': line.name, 'state': line.state, 'title': title})
        else:
            # Without a request, only announce the levels while the document is still in
            # its first status (draft, RFQ...): not on documents already processed.
            state_field = record._fields.get('state')
            if state_field and state_field.type == 'selection':
                selection = state_field._description_selection(self.env)
                if selection and record.state != selection[0][0]:
                    return False
            rule = self.env['dynamic.approval.rule']._match_rule(record, check_bypass=False)
            for level in rule.level_ids:
                steps.append({
                    'name': level.name, 'state': 'waiting',
                    'title': self.env._('Approval needed before "%(action)s". Approvers: '
                                        '%(users)s', action=rule.button_label or rule.method_name,
                                        users=', '.join(level._get_approvers().mapped('name'))),
                })
        return json.dumps(steps) if steps else False

    def _get_document(self):
        self.ensure_one()
        return self.env[self.res_model].browse(self.res_id).exists()

    def _post_on_document(self, body):
        for request in self:
            record = request._get_document()
            if record and hasattr(record, 'message_post'):
                record.sudo().message_post(body=body, author_id=self.env.user.partner_id.id)

    def _waiting_message(self):
        lines = []
        for request in self:
            line = request.current_line_id
            if request.state == 'pending' and line:
                lines.append(self.env._(
                    '%(document)s is waiting for approval (level %(level)s: %(users)s).',
                    document=request.res_name, level=line.name,
                    users=', '.join(line.approver_ids.mapped('name'))))
        return '\n'.join(lines)

    # ------------------------------------------------------------------
    # Approval History app: every step is also logged there
    # ------------------------------------------------------------------

    def _state_label(self, state):
        return dict(self._fields['state']._description_selection(self.env)).get(state, state)

    def _history_log_requested(self):
        self.ensure_one()
        first = self.line_ids[:1]
        return self._history_log(
            self.env._('Approval Requested: %s', self.button_label),
            new=self.env._('Waiting: level %s', first.name) if first else False,
            user=self.requested_by, date=self.request_date)

    def _history_log(self, action, old=False, new=False, note=False, line=None, user=None,
                     date=None):
        """Write one line in the Approval History app for the document of the request."""
        self.ensure_one()
        record = self._get_document()
        if not record:
            return self.env['approval.history']
        amount_field = record._fields.get('amount_total')
        currency = record.currency_id if 'currency_id' in record._fields \
            and record._fields['currency_id'].comodel_name == 'res.currency' else False
        return self.env['approval.history'].sudo().create({
            'res_model': self.res_model,
            'res_id': self.res_id,
            'res_name': record.display_name,
            'model_id': self.model_id.id,
            'field_label': self.env._('Dynamic Approval'),
            'old_value': old,
            'new_value': new,
            'action_name': action,
            'user_id': (user or self.env.user).id,
            'date': date or fields.Datetime.now(),
            'amount': record[amount_field.name] if amount_field
            and amount_field.type in ('monetary', 'float') else 0.0,
            'currency_id': (currency or self.env.company.currency_id).id,
            'note': note,
            'company_id': self.company_id.id,
            'dyn_request_id': self.id,
            'dyn_request_line_id': line.id if line else False,
        })

    def _history_backfill(self):
        """Log the steps of requests made before they were logged in Approval History."""
        logged = set(self.env['approval.history'].sudo().search(
            [('dyn_request_id', 'in', self.ids)]).mapped('dyn_request_id').ids)
        for request in self.filtered(lambda r: r.id not in logged):
            request._history_log_requested()
            for line in request.line_ids.filtered(lambda l: l.state in ('approved', 'rejected')):
                line._history_log_decision()
            if request.state in ('cancel', 'done'):
                # never before the steps it closes, even when written in the same second
                date = max(filter(None, [request.write_date, request.request_date,
                                         *request.line_ids.mapped('date')]))
                request._history_log(
                    self.env._('Approval Cancelled') if request.state == 'cancel'
                    else self.env._('Done: %s', request.button_label),
                    old=request._state_label('pending' if request.state == 'cancel'
                                             else 'approved'),
                    new=request._state_label(request.state),
                    user=request.write_uid, date=date)


class DynamicApprovalRequestLine(models.Model):
    _name = 'dynamic.approval.request.line'
    _description = 'Dynamic Approval Request Level'
    # ordering on request_id follows the request's own order (newest first)
    _order = 'request_id, sequence, id'

    request_id = fields.Many2one('dynamic.approval.request', required=True,
                                 ondelete='cascade', index=True)
    # shown in the "Approval History" tab of the documents; related fields are read as
    # superuser, so users who may not open the request itself still see its history
    request_date = fields.Datetime(related='request_id.request_date')
    requested_by = fields.Many2one(related='request_id.requested_by')
    button_label = fields.Char(related='request_id.button_label')
    request_state = fields.Selection(related='request_id.state', string='Request Status')
    sequence = fields.Integer()
    level_id = fields.Many2one('dynamic.approval.level', string='Level Setting',
                               ondelete='set null')
    name = fields.Char(string='Level', required=True)
    approver_ids = fields.Many2many('res.users', string='Approvers')
    state = fields.Selection([
        ('waiting', 'Not Started'),
        ('pending', 'Waiting'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ], default='waiting', required=True)
    user_id = fields.Many2one('res.users', string='Done By')
    date = fields.Datetime()
    note = fields.Text()

    def write(self, vals):
        old_states = {line.id: line.state for line in self} if 'state' in vals else {}
        res = super().write(vals)
        for line in self:
            if old_states.get(line.id) != line.state and line.state in ('approved', 'rejected'):
                line._history_log_decision()
        return res

    def _history_log_decision(self):
        self.ensure_one()
        request = self.request_id
        approved = self.state == 'approved'
        return request._history_log(
            self.env._('Approved: level %s', self.name) if approved
            else self.env._('Rejected: level %s', self.name),
            old=self.env._('Waiting'),
            new=dict(self._fields['state']._description_selection(self.env))[self.state],
            note=self.note or (request.reject_reason if not approved else False),
            line=self, user=self.user_id or self.env.user, date=self.date)
