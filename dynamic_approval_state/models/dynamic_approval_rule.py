import logging
import re
from collections import defaultdict

from lxml import etree

from odoo import Command, api, fields, models, tools
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools.safe_eval import safe_eval, test_python_expr

_logger = logging.getLogger(__name__)

# Non-stored computed fields added to each approved model so its form can show the
# approval status without changing the model's own fields.
DOCUMENT_FIELDS = {
    'x_dyn_approval_state': ('char', 'Approval Status', 'state'),
    'x_dyn_approval_info': ('char', 'Approval Details', 'info'),
    'x_dyn_approval_can_approve': ('boolean', 'Can Approve', 'can_approve'),
    'x_dyn_approval_steps': ('text', 'Approval Steps', 'steps'),
    'x_dyn_approval_history_ids': ('many2many', 'Approval History', 'history'),
}
APPROVE_CODE = "action = env['dynamic.approval.request'].action_approve_documents(records)"
REJECT_CODE = "action = env['dynamic.approval.request'].action_reject_documents(records)"
HISTORY_CODE = "action = env['approval.history'].action_open_for_records(model._name, records.ids)"
# Context key set by the web client controller once a click was checked, so the
# patched method (rules checking calls from code) does not check it a second time.
CODE_CALL_MARKER = 'dyn_approval_checked'
# Context key set by the web client controller on form saves of models with master data
# rules (New Record / Field Change), and the key set while an approved change is applied.
UI_RECORD_MARKER = 'dyn_approval_ui_record'
SKIP_RECORD_MARKER = 'dyn_approval_skip_record'
# Request method names of the master data triggers (no button behind them).
RECORD_METHODS = {'create': '_dyn_create', 'write': '_dyn_write'}
RECORD_LABELS = {'create': 'New Record', 'write': 'Change'}
# Document totals tried, in this order, when a rule has no amount field: company
# currency first (total_amount: purchase requests).
AMOUNT_FIELDS = ('amount_total_cc', 'amount_company_currency_signed', 'amount_total_signed',
                 'amount_total', 'total_amount', 'amount')
# One2many fields whose lines carry the analytic distribution checked against budgets.
BUDGET_LINE_FIELDS = ('order_line', 'invoice_line_ids', 'line_ids')
DATE_FIELDS = ('date_order', 'invoice_date', 'date', 'date_planned')
# Python conditions that the simple fields can express (upgrade to 19.0.1.9.0):
# "amount > 50000", "record.winner_order_id.amount_total_cc <= 20000", "... or budget_exceeded()"
SIMPLE_CONDITION_RE = re.compile(
    r'^(?:amount|record\.([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*))\s*(>|<=)\s*'
    r'(\d[\d,]*(?:\.\d+)?)(\s+or\s+budget_exceeded\(\))?$')
# Line amounts tried, in this order (price_total: purchase request lines, quantity x
# unit price).
LINE_AMOUNT_FIELDS = ('price_subtotal', 'price_total', 'balance')


class DynamicApprovalRule(models.Model):
    _name = 'dynamic.approval.rule'
    _description = 'Dynamic Approval Rule'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10,
                              help='When several rules match a document, the first one applies.')
    active = fields.Boolean(default=True)
    model_id = fields.Many2one(
        'ir.model', string='Model', required=True, ondelete='cascade',
        domain=[('transient', '=', False), ('model', 'not like', 'dynamic.approval%')])
    model_name = fields.Char(string='Model Name', related='model_id.model', store=True,
                             index=True)
    trigger = fields.Selection(
        [('button', 'Button'), ('create', 'New Record'), ('write', 'Field Change')],
        required=True, default='button',
        help='Button: the button waits for approval. New Record: a record saved from its form '
             'stays archived until approved. Field Change: changes of the listed fields are '
             'kept aside and applied once approved.')
    watched_field_ids = fields.Many2many(
        'ir.model.fields', 'dynamic_approval_rule_watched_field_rel', 'rule_id', 'field_id',
        string='Fields Needing Approval',
        domain="[('model_id', '=', model_id), ('store', '=', True), "
               "('name', 'not in', ('id', 'create_date', 'create_uid', 'write_date', "
               "'write_uid', 'active'))]")
    method_name = fields.Char(
        string='Button Method', required=True,
        help='Technical name of the button that needs approval, e.g. button_confirm on '
             'purchase orders, action_confirm on sales orders, action_post on invoices.')
    button_label = fields.Char(help='Name of the button shown to users, e.g. "Confirm Order".')
    button_choices = fields.Json(compute='_compute_button_choices')
    domain = fields.Char(string='Apply When', default='[]',
                         help='Only documents matching this filter need approval.')
    company_id = fields.Many2one('res.company', string='Company',
                                 help='Leave empty to apply to all companies.')
    level_ids = fields.One2many('dynamic.approval.level', 'rule_id', string='Approval Levels',
                                copy=True)
    bypass_group_ids = fields.Many2many(
        'res.groups', string='Can Skip Approval',
        help='Members of these groups run the button directly, without approval.')
    allow_self_approval = fields.Boolean(
        help='Allow the person who asked for approval to approve their own request.')
    auto_execute = fields.Boolean(
        string='Run Button When Approved',
        help='When the last level approves, run the button automatically on behalf of the '
             'requester. Otherwise the requester clicks the button again once approved. '
             'Buttons that open a wizard always need to be clicked again.')
    amount_field_path = fields.Char(
        string='Amount Field',
        help='Amount of the document checked against "More Than" / "Up To" and used by '
             'delegations. It can follow a relation, e.g. Winner Order > Total. Empty: the '
             'usual document total (company currency first).')
    amount_min = fields.Float(
        string='More Than',
        help='Approval is needed only when the amount is more than this. 0: no lower limit.')
    amount_max = fields.Float(
        string='Up To',
        help='Approval is needed only when the amount is at most this. 0: no upper limit.')
    budget_check = fields.Selection(
        [('none', 'Not checked'),
         ('or_over', 'Also when over budget'),
         ('only_over', 'Only when over budget'),
         ('only_within', 'Only when within budget')],
        string='Budget', default='none', required=True,
        help='Also when over budget: the rule applies when the amount matches or the '
             'document goes over its budget. Only when over / within budget: the amount must '
             'match and the budget must be over / within.')
    python_condition = fields.Text(
        string='Python Condition', groups='base.group_system',
        help='Administrators only. Optional Python expression, checked after the other '
             'conditions. Available: record, amount, budget_exceeded(), user. E.g. '
             'record.amount > 0.8 * record.order_id.amount_total.')
    check_code_calls = fields.Boolean(
        string='Also Check Calls From Code',
        help='Also refuse the button when other code runs it (automations, other modules, '
             'scheduled actions) and the document has no approved request.')
    request_count = fields.Integer(compute='_compute_request_count')

    @api.model
    def _extract_button_choices(self, arch):
        """Object buttons of a form arch as [{'method', 'label'}], in form order. A label
        can belong to several methods and a method to several labels; buttons without a
        label are listed under their method name."""
        try:
            root = etree.fromstring(arch)
        except etree.XMLSyntaxError:
            return []
        choices, seen = [], set()
        for node in root.iter('button'):
            method = node.get('name')
            if node.get('type') != 'object' or not method:
                continue
            label = (node.get('string') or '').strip() or method
            if (method, label) not in seen:
                seen.add((method, label))
                choices.append({'method': method, 'label': label})
        return choices

    @api.model
    def _get_button_choices(self, model_name):
        if not model_name or model_name not in self.env:
            return []
        try:
            arch = self.env[model_name].sudo().get_view(view_type='form')['arch']
        except Exception:  # noqa: BLE001 - the list only helps the user pick a button
            _logger.debug('Could not read buttons of %s', model_name, exc_info=True)
            return []
        return self._extract_button_choices(arch)

    @api.depends('model_id')
    def _compute_button_choices(self):
        for rule in self:
            rule.button_choices = self._get_button_choices(rule.model_id.model)

    @api.onchange('button_label')
    def _onchange_button_label(self):
        """Fill the method of the chosen label. A label shared by several methods
        leaves the choice to the user, unless the current method is one of them."""
        if self.trigger != 'button' or not self.button_label:
            return
        methods = [choice['method'] for choice in self._get_button_choices(self.model_id.model)
                   if choice['label'] == self.button_label]
        if not methods or self.method_name in methods:
            return
        self.method_name = methods[0] if len(methods) == 1 else False

    def _compute_request_count(self):
        counts = dict(self.env['dynamic.approval.request']._read_group(
            [('rule_id', 'in', self.ids)], ['rule_id'], ['__count']))
        for rule in self:
            rule.request_count = counts.get(rule, 0)

    @api.constrains('model_id', 'method_name', 'trigger')
    def _check_method(self):
        for rule in self.filtered(lambda r: r.trigger == 'button'):
            method = (rule.method_name or '').strip()
            if method.startswith('_') or not callable(
                    getattr(self.env[rule.model_name], method, None)):
                raise ValidationError(self.env._(
                    'Model "%(model)s" has no public method "%(method)s".',
                    model=rule.model_id.name, method=method))

    @api.constrains('level_ids', 'active')
    def _check_levels(self):
        for rule in self:
            if rule.active and not rule.level_ids:
                raise ValidationError(self.env._(
                    'Rule "%s" needs at least one approval level.', rule.name))

    @api.constrains('trigger', 'model_id', 'watched_field_ids')
    def _check_record_trigger(self):
        for rule in self:
            if rule.trigger == 'create' and 'active' not in self.env[rule.model_name]._fields:
                raise ValidationError(self.env._(
                    'Model "%s" cannot be archived: it cannot wait for approval of new records.',
                    rule.model_id.name))
            if rule.trigger == 'write' and not rule.watched_field_ids:
                raise ValidationError(self.env._(
                    'Rule "%s" needs the fields whose changes are approved.', rule.name))

    @api.constrains('python_condition')
    def _check_python_condition(self):
        for rule in self.filtered('python_condition'):
            message = test_python_expr(rule.python_condition.strip(), mode='eval')
            if message:
                raise ValidationError(message)

    def _amount_path_field(self, path=None):
        """Last field of the amount path (follows many2one relations), or None."""
        self.ensure_one()
        path = path if path is not None else self.amount_field_path
        if not path or not self.model_name or self.model_name not in self.env:
            return None
        Model = self.env[self.model_name]
        names = path.split('.')
        for i, name in enumerate(names):
            field = Model._fields.get(name)
            if not field:
                return None
            if i < len(names) - 1:
                if field.type != 'many2one':
                    return None
                Model = self.env[field.comodel_name]
        return field

    @api.constrains('amount_field_path', 'model_id')
    def _check_amount_field(self):
        for rule in self.filtered('amount_field_path'):
            field = rule._amount_path_field()
            if not field or field.type not in ('monetary', 'float', 'integer'):
                raise ValidationError(self.env._(
                    'The amount field of rule "%s" must be a number or an amount of its '
                    'document.', rule.name))

    @api.constrains('amount_min', 'amount_max')
    def _check_amount_limits(self):
        for rule in self:
            if rule.amount_min < 0 or rule.amount_max < 0:
                raise ValidationError(self.env._(
                    'Amounts of rule "%s" cannot be negative.', rule.name))
            if rule.amount_max and rule.amount_max < rule.amount_min:
                raise ValidationError(self.env._(
                    '"Up To" of rule "%s" must be more than "More Than".', rule.name))

    @api.constrains('domain', 'model_id')
    def _check_domain(self):
        for rule in self:
            try:
                self.env[rule.model_name].search_count(rule._get_domain(), limit=1)
            except Exception as e:  # noqa: BLE001
                raise ValidationError(self.env._('Invalid "Apply When" filter: %s', e)) from e

    @api.model
    def _record_trigger_vals(self, vals):
        trigger = vals.get('trigger')
        if trigger in RECORD_METHODS:
            vals['method_name'] = RECORD_METHODS[trigger]
            if not vals.get('button_label'):
                vals['button_label'] = self.env._(RECORD_LABELS[trigger])
        elif vals.get('method_name'):
            vals['method_name'] = vals['method_name'].strip()
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._record_trigger_vals(vals) for vals in vals_list]
        rules = super().create(vals_list)
        self.env.registry.clear_cache()
        self._sync_document_ui(set(rules.mapped('model_name')))
        if any(rules.mapped('check_code_calls')):
            self._update_registry()
        return rules

    def write(self, vals):
        vals = self._record_trigger_vals(vals)
        models_before = set(self.mapped('model_name'))
        res = super().write(vals)
        self.env.registry.clear_cache()
        if {'model_id', 'active'} & vals.keys():
            self._sync_document_ui(models_before | set(self.mapped('model_name')))
        if {'model_id', 'method_name', 'active', 'check_code_calls'} & vals.keys():
            self._update_registry()
        return res

    def unlink(self):
        if self.env['dynamic.approval.request'].search_count(
                [('rule_id', 'in', self.ids)], limit=1):
            raise UserError(self.env._(
                'This rule already has approval requests. Archive it instead of deleting it.'))
        model_names = set(self.mapped('model_name'))
        code_checked = any(self.mapped('check_code_calls'))
        res = super().unlink()
        self.env.registry.clear_cache()
        self._sync_document_ui(model_names)
        if code_checked:
            self._update_registry()
        return res

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    @api.model
    @tools.ormcache()
    def _get_guard_map(self):
        """{model name: frozenset(button methods)} of the active rules. Read on every
        button click, hence cached."""
        guard_map = {}
        for rule in self.sudo().search([]):
            guard_map.setdefault(rule.model_name, set()).add(rule.method_name)
        return {model: frozenset(methods) for model, methods in guard_map.items()}

    def _get_domain(self):
        self.ensure_one()
        return safe_eval(self.domain or '[]', {'uid': self.env.uid, 'user': self.env.user})

    @api.model
    def _match_rule(self, record, method=None, check_bypass=True, code_call=False):
        """First active rule that requires approval for ``method`` (any button when
        not given) on ``record``. ``code_call``: only rules that also check calls made
        from code."""
        domain = [('model_name', '=', record._name)]
        if method:
            domain.append(('method_name', '=', method))
        else:
            domain.append(('trigger', '=', 'button'))
        if code_call:
            domain.append(('check_code_calls', '=', True))
        rules = self.sudo().search(domain)
        user_groups = self.env.user.all_group_ids
        for rule in rules:
            if check_bypass and rule.bypass_group_ids & user_groups:
                continue
            if rule.company_id and 'company_id' in record._fields \
                    and record.company_id and record.company_id != rule.company_id:
                continue
            if record.sudo().filtered_domain(rule._get_domain()) \
                    and rule._eval_condition(record):
                return rule
        return self.browse()

    @api.model
    def _simple_vals_from_python(self, expression):
        """Simple field values equal to a Python condition of the forms used before
        19.0.1.9.0 (``amount > N``, ``record.path <= N``, ``... or budget_exceeded()``,
        ``budget_exceeded()``), or None when the expression is anything else."""
        expression = (expression or '').strip()
        if expression == 'budget_exceeded()':
            return {'budget_check': 'only_over'}
        match = SIMPLE_CONDITION_RE.match(expression)
        if not match:
            return None
        path, operator, number, or_budget = match.groups()
        vals = {'amount_min' if operator == '>' else 'amount_max':
                float(number.replace(',', ''))}
        if path:
            vals['amount_field_path'] = path
        if or_budget:
            vals['budget_check'] = 'or_over'
        return vals

    def _convert_python_conditions(self):
        """Move simple Python conditions into the simple fields (upgrade to 19.0.1.9.0)."""
        for rule in self.sudo().filtered('python_condition'):
            vals = self._simple_vals_from_python(rule.python_condition)
            if not vals:
                continue
            try:
                with self.env.cr.savepoint():
                    rule.write({**vals, 'python_condition': False})
            except (ValidationError, UserError):
                _logger.warning('Python condition of approval rule %s kept: %s', rule.id,
                                rule.python_condition)

    def _amount_matches(self, amount):
        return (not self.amount_min or amount > self.amount_min) \
            and (not self.amount_max or amount <= self.amount_max)

    def _eval_condition(self, record):
        """Amount range and budget check, then the administrators' Python condition."""
        self.ensure_one()
        record = record.sudo()
        amount = self._get_document_amount(record)
        matches = self._amount_matches(amount)
        if self.budget_check == 'or_over':
            matches = matches or self._budget_exceeded(record)
        elif self.budget_check == 'only_over':
            matches = matches and self._budget_exceeded(record)
        elif self.budget_check == 'only_within':
            matches = matches and not self._budget_exceeded(record)
        python_condition = (self.sudo().python_condition or '').strip()
        if not matches or not python_condition:
            return matches
        context = {
            'record': record,
            'amount': amount,
            'budget_exceeded': lambda missing_is_exceeded=False: self._budget_exceeded(
                record, missing_is_exceeded=missing_is_exceeded),
            'user': self.env.user,
        }
        try:
            return bool(safe_eval(python_condition, context))
        except Exception as e:  # noqa: BLE001 - shown to the user, who asks the admin
            raise UserError(self.env._(
                'The Python condition of approval rule "%(rule)s" failed on %(document)s: '
                '%(error)s', rule=self.name, document=record.display_name, error=e)) from e

    def _get_document_amount(self, record):
        """Amount of ``record`` for conditions and delegations, always positive."""
        self.ensure_one()
        record = record.sudo()
        if self.amount_field_path:
            if not self._amount_path_field():
                return 0.0
            value = record
            for name in self.amount_field_path.split('.'):
                value = value[name]
            return abs(value or 0.0)
        for name in AMOUNT_FIELDS:
            field = record._fields.get(name)
            if field and field.type in ('monetary', 'float'):
                return abs(record[name] or 0.0)
        return 0.0

    # ------------------------------------------------------------------
    # Budget (Odoo Budget app, used when installed)
    # ------------------------------------------------------------------

    def _budget_exceeded(self, record, missing_is_exceeded=False):
        """True when the lines of ``record`` spend more on an analytic account than its
        open expense budget still allows (budget - committed/achieved).
        ``missing_is_exceeded``: an analytic account without budget counts as over."""
        if 'budget.line' not in self.env:
            return False
        record = record.sudo()
        spent = self._budget_amounts_by_account(record)
        if not spent:
            return False
        BudgetLine = self.env['budget.line'].sudo()
        used_field = 'committed_amount' if 'committed_amount' in BudgetLine._fields \
            else 'achieved_amount'
        day = self._budget_date(record)
        company = record.company_id if 'company_id' in record._fields and record.company_id \
            else self.env.company
        plan_fnames = BudgetLine._get_plan_fnames()
        for account_id, amount in spent.items():
            lines = BudgetLine.search(Domain.AND([
                [('budget_analytic_state', '=', 'confirmed'),
                 ('budget_analytic_id.budget_type', 'in', ('expense', 'both')),
                 ('date_from', '<=', day), ('date_to', '>=', day),
                 ('company_id', 'in', [company.id, False])],
                Domain.OR([[(fname, '=', account_id)] for fname in plan_fnames]),
            ]))
            if not lines:
                if missing_is_exceeded:
                    return True
                continue
            available = sum(line.budget_amount - line[used_field] for line in lines)
            if company.currency_id.compare_amounts(amount, available) > 0:
                return True
        return False

    def _budget_amounts_by_account(self, record):
        """{analytic account id: amount in company currency} of the lines of ``record``."""
        lines = None
        for name in BUDGET_LINE_FIELDS:
            field = record._fields.get(name)
            if field and field.type == 'one2many' \
                    and 'analytic_distribution' in self.env[field.comodel_name]._fields:
                lines = record[name]
                break
        if lines is None:
            return {}
        currency = record.currency_id if 'currency_id' in record._fields else False
        company = record.company_id if 'company_id' in record._fields and record.company_id \
            else self.env.company
        day = self._budget_date(record)
        spent = defaultdict(float)
        for line in lines:
            amount = next((abs(line[name] or 0.0) for name in LINE_AMOUNT_FIELDS
                           if name in line._fields), 0.0)
            if currency and currency != company.currency_id:
                amount = currency._convert(amount, company.currency_id, company, day)
            for key, percent in (line.analytic_distribution or {}).items():
                for account_id in str(key).split(','):
                    spent[int(account_id)] += amount * percent / 100.0
        return spent

    def _budget_date(self, record):
        for name in DATE_FIELDS:
            if name in record._fields and record[name]:
                return fields.Date.to_date(record[name])
        return fields.Date.context_today(self)

    # ------------------------------------------------------------------
    # Calls from code (rules with "Also Check Calls From Code")
    # ------------------------------------------------------------------

    def _update_registry(self):
        """Re-install the method patches after a change, and notify other workers."""
        if self.env.registry.ready and not self.env.context.get('import_file'):
            self._unregister_hook()
            self._register_hook()
            self.env.registry.registry_invalidated = True

    def _register_hook(self):
        super()._register_hook()

        def make_guard(method_name):
            def guarded(records, *args, **kwargs):
                Rule = records.env['dynamic.approval.rule']
                to_check = records
                marker = records.env.context.get(CODE_CALL_MARKER)
                if marker and marker[0] == records._name and marker[1] == method_name:
                    to_check = records.browse(set(records.ids) - set(marker[2]))
                approved = Rule._approval_check_code(to_check, method_name) \
                    if to_check else Rule.env['dynamic.approval.request']
                result = guarded.origin(records, *args, **kwargs)
                approved._mark_done()
                return result
            return guarded

        registry = self.env.registry
        if not hasattr(registry, '_dyn_approval_patched'):
            registry._dyn_approval_patched = set()
        patched = registry._dyn_approval_patched
        for model_name, method_name in self._get_code_guard_pairs():
            ModelClass = self.env.registry.get(model_name)
            if ModelClass is None or (model_name, method_name) in patched:
                continue
            origin = getattr(ModelClass, method_name, None)
            if not callable(origin) or getattr(origin, '_api_model', False):
                continue
            guard = make_guard(method_name)
            guard.origin = origin
            setattr(ModelClass, method_name, guard)
            patched.add((model_name, method_name))

    def _unregister_hook(self):
        """Remove the patches installed by _register_hook()."""
        patched = getattr(self.env.registry, '_dyn_approval_patched', set())
        for model_name, method_name in patched:
            ModelClass = self.env.registry.get(model_name)
            if ModelClass is not None and method_name in vars(ModelClass):
                delattr(ModelClass, method_name)
        patched.clear()
        super()._unregister_hook()

    def _get_code_guard_pairs(self):
        self.env.cr.execute("""
            SELECT DISTINCT model_name, method_name FROM dynamic_approval_rule
             WHERE active AND check_code_calls AND trigger = 'button'
        """)
        return self.env.cr.fetchall()

    # ------------------------------------------------------------------
    # Master data: New Record / Field Change triggers
    # ------------------------------------------------------------------

    @api.model
    @tools.ormcache()
    def _get_record_rule_map(self):
        """{model name: frozenset(triggers)} of the active master data rules. Read on every
        create / write of every model, hence cached."""
        rule_map = {}
        for rule in self.sudo().search([('trigger', 'in', tuple(RECORD_METHODS))]):
            rule_map.setdefault(rule.model_name, set()).add(rule.trigger)
        return {model: frozenset(triggers) for model, triggers in rule_map.items()}

    @api.model
    def _hold_new_records(self, records, code_call):
        """Archive the new ``records`` needing approval and ask for it."""
        Request = self.env['dynamic.approval.request']
        for record in records:
            if not record.active:
                continue
            rule = self._match_rule(record, RECORD_METHODS['create'], code_call=code_call)
            if not rule:
                continue
            record.sudo().with_context(**{SKIP_RECORD_MARKER: True}).active = False
            Request._create_for(record, rule, RECORD_METHODS['create'])

    @api.model
    def _hold_unarchive(self, records, code_call):
        """Unarchiving a new record waiting for approval is refused; after a rejection it
        asks for approval again.

        :return: ids of the records kept archived
        """
        Request = self.env['dynamic.approval.request']
        held = set()
        method = RECORD_METHODS['create']
        for record in records.filtered(lambda r: not r.active):
            last = Request.sudo().search([
                ('res_model', '=', record._name), ('res_id', '=', record.id),
                ('method_name', '=', method), ('state', '!=', 'cancel')], order='id desc', limit=1)
            if not last or last.state == 'done':
                continue
            if last.state in ('pending', 'approved'):
                raise UserError(self.env._(
                    '%s is waiting for approval: it is activated once approved.',
                    record.display_name))
            rule = self._match_rule(record, method, code_call=code_call)
            if rule:
                Request._create_for(record, rule, method)
                held.add(record.id)
        return held

    @api.model
    def _hold_changes(self, records, vals, code_call):
        """Ask approval for the changes of watched fields in ``vals``.

        :return: {record id: set of field names kept aside until approved}
        """
        Request = self.env['dynamic.approval.request']
        held = {}
        for record in records:
            rule = self._match_rule(record, RECORD_METHODS['write'], code_call=code_call)
            if not rule or Request.sudo().search_count([
                    ('res_model', '=', record._name), ('res_id', '=', record.id),
                    ('method_name', '=', RECORD_METHODS['create']),
                    ('state', '!=', 'done')], limit=1):
                # never approved yet: still a draft, its first approval covers the changes
                continue
            changed = {fname: vals[fname] for fname in rule.watched_field_ids.mapped('name')
                       if fname in vals and self._is_changed(record, fname, vals[fname])}
            if not changed:
                continue
            if self._find_open_request(record, RECORD_METHODS['write']):
                raise UserError(self.env._(
                    'A change of %s is already waiting for approval. Wait for the decision '
                    'before changing it again.', record.display_name))
            Request._create_for(record, rule, RECORD_METHODS['write'], changes=changed)
            held[record.id] = set(changed)
        return held

    @api.model
    def _is_changed(self, record, fname, value):
        field = record._fields[fname]
        if field.type in ('one2many', 'many2many'):
            return bool(value)
        new = field.convert_to_record(field.convert_to_cache(value, record), record)
        return new != record[fname]

    @api.model
    def _approval_check_code(self, records, method):
        """Records run by code: refuse those that need an approval they do not have."""
        approved = self.env['dynamic.approval.request']
        for record in records.exists():
            rule = self._match_rule(record, method, code_call=True)
            if not rule:
                continue
            request = self._find_open_request(record, method)
            if request.state != 'approved':
                raise UserError(self.env._(
                    '%(document)s needs approval before "%(action)s". Use the button on '
                    'the document to request it.', document=record.display_name,
                    action=rule.button_label or method))
            approved |= request
        return approved

    def _find_open_request(self, record, method):
        return self.env['dynamic.approval.request'].sudo().search([
            ('res_model', '=', record._name), ('res_id', '=', record.id),
            ('method_name', '=', method), ('state', 'in', ('pending', 'approved')),
        ], order='id desc', limit=1)

    @api.model
    def _approval_check(self, model, method, ids, context):
        """Called when a user clicks a guarded button.

        :return: (ids allowed to run the button now, their approved requests to close
                  once the button ran, notification action or None)
        """
        records = self.env[model].with_context(context).browse(ids).exists()
        allowed = records.browse()
        approved = created = waiting = self.env['dynamic.approval.request']
        for record in records:
            rule = self._match_rule(record, method)
            if not rule:
                allowed |= record
                continue
            request = self._find_open_request(record, method)
            if request.state == 'approved':
                allowed |= record
                approved |= request
            elif request.state == 'pending':
                waiting |= request
            else:
                created |= self.env['dynamic.approval.request']._create_for(record, rule, method)

        if waiting and not created and not allowed:
            raise UserError(waiting._waiting_message())
        notification = None
        if created or waiting:
            notification = {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': self.env._('Approval requested'),
                    'message': (created | waiting)._waiting_message(),
                    'type': 'warning',
                    'sticky': False,
                    'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
                },
            }
        return allowed.ids, approved, notification

    @api.model
    def _approval_check_strict(self, model, method, ids, context):
        """Same check for direct RPC calls: refuse instead of creating a request."""
        records = self.env[model].with_context(context).browse(ids).exists()
        approved = self.env['dynamic.approval.request']
        for record in records:
            rule = self._match_rule(record, method)
            if not rule:
                continue
            request = self._find_open_request(record, method)
            if request.state != 'approved':
                raise UserError(self.env._(
                    '%(document)s needs approval before this action. Use the button on '
                    'the document to request it.', document=record.display_name))
            approved |= request
        return approved

    # ------------------------------------------------------------------
    # Status banner and Approve / Reject buttons on the approved models
    # ------------------------------------------------------------------

    @api.model
    def _sync_document_ui(self, model_names):
        active_models = set(self.sudo().search(
            [('model_name', 'in', list(model_names))]).mapped('model_name'))
        self._remove_document_ui(set(model_names) - active_models)
        for model_name in active_models:
            self._ensure_document_ui(model_name)

    @api.model
    def _trigger_document_ui_sync(self):
        self.env.ref('dynamic_approval_state.ir_cron_dynamic_approval_sync')._trigger()

    @api.model
    def _sync_all_document_ui(self):
        """Refresh what was added to the approved models (run by a scheduled action)."""
        model_names = set(self.sudo().search([]).mapped('model_name'))
        self._sync_document_ui({name for name in model_names if name in self.env})

    @api.model
    def _ensure_document_ui(self, model_name):
        model = self.env['ir.model'].sudo()._get(model_name)
        Fields = self.env['ir.model.fields'].sudo()
        existing = set(Fields.search([('model', '=', model_name),
                                      ('name', 'in', list(DOCUMENT_FIELDS))]).mapped('name'))
        missing = [name for name in DOCUMENT_FIELDS if name not in existing]
        if missing:
            vals_list = []
            for name in missing:
                ttype, label, key = DOCUMENT_FIELDS[name]
                vals = {
                    'model_id': model.id,
                    'name': name,
                    'field_description': label,
                    'ttype': ttype,
                    'state': 'manual',
                    'store': False,
                    'readonly': True,
                    'copied': False,
                    'compute': (
                        "for record in self:\n"
                        f"    record['{name}'] = self.env['dynamic.approval.request']"
                        f".get_document_approval_value(record, '{key}')"),
                }
                if ttype == 'many2many':
                    # not stored: the relation table is never created
                    vals.update({
                        'relation': 'dynamic.approval.request.line',
                        'relation_table': f'x_dyn_approval_hist_{model.id}_rel',
                        'column1': 'document_id',
                        'column2': 'line_id',
                    })
                vals_list.append(vals)
            Fields.create(vals_list)

        # Without groups, Odoo requires write access on the document to run a server
        # action; approvers often only have read access (e.g. "Own Documents Only"), and
        # the action itself checks that the user is an approver of the current level.
        Action = self.env['ir.actions.server'].sudo()
        internal = self.env.ref('base.group_user')
        actions = {}
        for key, name, code in (('approve', self.env._('Approve'), APPROVE_CODE),
                                ('reject', self.env._('Reject'), REJECT_CODE)):
            action = Action.search([('model_id', '=', model.id), ('code', '=', code)], limit=1)
            if action and action.group_ids != internal:
                action.group_ids = internal
            actions[key] = action or Action.create({
                'name': name, 'model_id': model.id, 'state': 'code', 'code': code,
                'group_ids': [Command.set(internal.ids)],
            })
        if not Action.search_count([('model_id', '=', model.id), ('code', '=', HISTORY_CODE)]):
            Action.create({
                'name': self.env._('Approval History'), 'model_id': model.id,
                'binding_model_id': model.id, 'binding_view_types': 'list,form',
                'state': 'code', 'code': HISTORY_CODE,
                'group_ids': [Command.set(internal.ids)],
            })

        View = self.env['ir.ui.view'].sudo()
        view_name = f'dynamic.approval.state.{model_name}'
        form_view = View.search([('model', '=', model_name), ('type', '=', 'form'),
                                 ('mode', '=', 'primary'), ('inherit_id', '=', False)],
                                order='priority, id', limit=1)
        if not form_view:
            return
        own_view = View.search([('name', '=', view_name)], limit=1)
        try:
            with self.env.cr.savepoint():
                # (Re)written so that forms extended by an older version get refreshed.
                arch = self._build_document_arch(form_view, actions)
                if own_view:
                    if own_view.arch_db != arch or own_view.inherit_id != form_view:
                        own_view.write({'arch_db': arch, 'inherit_id': form_view.id})
                else:
                    View.create({
                        'name': view_name,
                        'model': model_name,
                        'inherit_id': form_view.id,
                        'mode': 'extension',
                        'priority': 99,
                        'arch_db': arch,
                    })
        except Exception:  # noqa: BLE001 - approvals still work without the banner
            _logger.warning('Could not add the approval banner to %s', model_name,
                            exc_info=True)

    @api.model
    def _build_document_arch(self, form_view, actions):
        # our own extension never adds a header, sheet or status bar, so it does not
        # matter whether it is already part of the combined arch
        combined = form_view._get_combined_arch()
        has_header = combined.find('header') is not None
        has_sheet = combined.find('sheet') is not None
        has_statusbar = combined.find("header/field[@widget='statusbar']") is not None
        steps = ('<field name="x_dyn_approval_steps" widget="dyn_approval_steps" '
                 'invisible="not x_dyn_approval_steps"/>')
        buttons = f"""
            <button type="action" name="{actions['approve'].id}" string="Approve"
                    class="btn-success" icon="fa-check" invisible="not x_dyn_approval_can_approve"/>
            <button type="action" name="{actions['reject'].id}" string="Reject"
                    class="btn-danger" icon="fa-times" invisible="not x_dyn_approval_can_approve"/>"""
        banner = f"""
            <field name="x_dyn_approval_state" invisible="1"/>
            <field name="x_dyn_approval_can_approve" invisible="1"/>
            {'' if has_header else f'<div class="o_dyn_approval_buttons">{buttons}{steps}</div>'}
            <div class="alert alert-warning mb-0 text-center" role="alert"
                 invisible="x_dyn_approval_state != 'pending'">
                <i class="fa fa-hourglass-half me-1" title="Waiting for approval"/>
                <field name="x_dyn_approval_info" class="d-inline"/>
            </div>
            <div class="alert alert-success mb-0 text-center" role="alert"
                 invisible="x_dyn_approval_state != 'approved'">
                <i class="fa fa-check-circle me-1" title="Approved"/>
                <field name="x_dyn_approval_info" class="d-inline"/>
            </div>
            <div class="alert alert-danger mb-0 text-center" role="alert"
                 invisible="x_dyn_approval_state != 'rejected'">
                <i class="fa fa-times-circle me-1" title="Rejected"/>
                <field name="x_dyn_approval_info" class="d-inline"/>
            </div>"""
        if has_sheet:
            banner_spec = f'<xpath expr="/form/sheet" position="before">{banner}</xpath>'
        elif has_header:
            banner_spec = f'<xpath expr="/form/header" position="after">{banner}</xpath>'
        else:
            banner_spec = f'<xpath expr="/form/*[1]" position="before">{banner}</xpath>'
        history_page = """
            <page string="Approval History" name="dyn_approval_history"
                  invisible="not x_dyn_approval_history_ids">
                <field name="x_dyn_approval_history_ids" nolabel="1" readonly="1">
                    <list create="0" delete="0" edit="0" no_open="1"
                          decoration-success="state == 'approved'"
                          decoration-danger="state == 'rejected'"
                          decoration-warning="state == 'pending'"
                          decoration-muted="state == 'waiting' or request_state == 'cancel'">
                        <field name="request_date" string="Requested On"/>
                        <field name="requested_by" widget="many2one_avatar_user"
                               optional="hide"/>
                        <field name="button_label" string="Action" optional="hide"/>
                        <field name="name"/>
                        <field name="approver_ids" widget="many2many_avatar_user"/>
                        <field name="state" widget="badge"
                               decoration-success="state == 'approved'"
                               decoration-danger="state == 'rejected'"
                               decoration-warning="state == 'pending'"/>
                        <field name="user_id" widget="many2one_avatar_user"/>
                        <field name="date"/>
                        <field name="note" string="Comment" width="220px"/>
                        <field name="request_state" optional="hide"/>
                    </list>
                </field>
            </page>"""
        if combined.xpath("sheet//notebook[not(ancestor::field)]"):
            history_spec = ('<xpath expr="/form/sheet//notebook[not(ancestor::field)]" '
                            f'position="inside">{history_page}</xpath>')
        elif has_sheet:
            history_spec = (f'<xpath expr="/form/sheet" position="inside">'
                            f'<notebook>{history_page}</notebook></xpath>')
        else:
            history_spec = (f'<xpath expr="/form" position="inside">'
                            f'<notebook>{history_page}</notebook></xpath>')
        header_spec = ''
        if has_header:
            # approval steps go just before the document's own status bar
            header_spec = f'<xpath expr="/form/header" position="inside">{buttons}' + (
                f'</xpath><xpath expr="/form/header/field[@widget=\'statusbar\']" '
                f'position="before">{steps}</xpath>' if has_statusbar
                else f'{steps}</xpath>')
        return f'<data>{header_spec}{banner_spec}{history_spec}</data>'

    @api.model
    def _remove_document_ui(self, model_names):
        for model_name in model_names:
            if not model_name:
                continue
            self.env['ir.ui.view'].sudo().search(
                [('name', '=', f'dynamic.approval.state.{model_name}')]).unlink()
            self.env['ir.actions.server'].sudo().search([
                ('model_id.model', '=', model_name),
                ('code', 'in', (APPROVE_CODE, REJECT_CODE, HISTORY_CODE)),
            ]).unlink()
            self.env['ir.model.fields'].sudo().search([
                ('model', '=', model_name), ('name', 'in', list(DOCUMENT_FIELDS)),
                ('state', '=', 'manual'),
            ]).unlink()

    def action_view_change_history(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Change History'),
            'res_model': 'approval.history',
            'view_mode': 'list,form',
            'domain': ['|', '&', ('res_model', '=', self._name), ('res_id', '=', self.id),
                       '&', ('res_model', '=', self.level_ids._name),
                       ('res_id', 'in', self.level_ids.ids)],
            'context': {'create': False},
        }

    def action_view_requests(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'dynamic_approval_state.action_dynamic_approval_request')
        action['domain'] = [('rule_id', '=', self.id)]
        action['context'] = {}
        return action


class DynamicApprovalLevel(models.Model):
    _name = 'dynamic.approval.level'
    _description = 'Dynamic Approval Level'
    _order = 'sequence, id'

    rule_id = fields.Many2one('dynamic.approval.rule', required=True, ondelete='cascade',
                              index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Level', required=True)
    user_ids = fields.Many2many('res.users', string='Approvers',
                                domain=[('share', '=', False)])
    group_ids = fields.Many2many('res.groups', string='Approver Groups',
                                 help='Every member of these groups can approve this level.')
    requester_approver = fields.Selection(
        [('manager', "Requester's Manager"),
         ('department_manager', "Requester's Department Manager")],
        string='Requester Based',
        help="Also approved by the requester's manager or the manager of the requester's "
             "department (Employees app).")

    @api.constrains('user_ids', 'group_ids', 'requester_approver')
    def _check_approvers(self):
        for level in self:
            if not level.user_ids and not level.group_ids and not level.requester_approver:
                raise ValidationError(self.env._(
                    'Set at least one approver or approver group on level "%s".', level.name))

    @api.model_create_multi
    def create(self, vals_list):
        levels = super().create(vals_list)
        # constraints only run for the fields given: check levels created without any
        levels._check_approvers()
        return levels

    def _get_approvers(self, requester=None):
        self.ensure_one()
        users = self.user_ids | self.group_ids.all_user_ids \
            | self._get_requester_approvers(requester or self.env.user)
        return users.filtered(lambda u: u.active and not u.share)

    def _get_requester_approvers(self, requester):
        self.ensure_one()
        if not self.requester_approver or 'employee_id' not in requester._fields:
            return self.env['res.users']
        employee = requester.sudo().employee_id
        if self.requester_approver == 'manager':
            return employee.parent_id.user_id
        return employee.department_id.manager_id.user_id
