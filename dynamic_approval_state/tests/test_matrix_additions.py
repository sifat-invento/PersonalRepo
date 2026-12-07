from datetime import date, timedelta
from unittest import skipUnless

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.dynamic_approval_state.models.dynamic_approval_rule import CODE_CALL_MARKER


class MatrixCommon:
    """Users and a partner rule (``action_archive``) shared by the authority matrix
    additions: requester's manager, delegation, Python condition, budget and code
    calls."""

    @classmethod
    def _setup_matrix(cls):
        group_internal = cls.env.ref('base.group_user')

        def user(login, extra=()):
            return cls.env['res.users'].create({
                'name': login.replace('_', ' ').title(), 'login': login,
                'group_ids': [Command.set([group_internal.id, *extra])],
            })

        cls.requester = user('mx_requester', [cls.env.ref('base.group_partner_manager').id])
        cls.ceo = user('mx_ceo')
        cls.agm = user('mx_agm')
        cls.sr_gm = user('mx_sr_gm')
        cls.Rule = cls.env['dynamic.approval.rule']
        cls.partner_model = cls.env['ir.model']._get('res.partner')

    @classmethod
    def _make_rule(cls, **vals):
        return cls.Rule.create({
            'name': 'Archive partners',
            'model_id': cls.partner_model.id,
            'method_name': 'action_archive',
            'button_label': 'Archive',
            'level_ids': [Command.create({'name': 'CEO', 'user_ids': cls.ceo.ids})],
            **vals,
        })

    def _click(self, records, user=None):
        Rule = self.Rule.with_user(user or self.requester)
        return Rule._approval_check(records._name, 'action_archive', records.ids, {})

    def _request(self, record):
        return self.env['dynamic.approval.request'].search(
            [('res_model', '=', record._name), ('res_id', '=', record.id)], limit=1)


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestPythonCondition(MatrixCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_matrix()
        cls.rule = cls._make_rule(amount_field_path='partner_latitude',
                                  python_condition='amount > 50000')
        cls.big = cls.env['res.partner'].create({'name': 'Big', 'partner_latitude': 60000})
        cls.small = cls.env['res.partner'].create({'name': 'Small', 'partner_latitude': 100})

    def test_condition_true_needs_approval(self):
        allowed, _approved, notification = self._click(self.big)
        self.assertFalse(allowed)
        self.assertTrue(notification)
        self.assertEqual(self._request(self.big).state, 'pending')

    def test_condition_false_runs_directly(self):
        allowed, _approved, _notification = self._click(self.small)
        self.assertEqual(allowed, self.small.ids)
        self.assertFalse(self._request(self.small))

    def test_condition_can_compare_two_fields(self):
        """Vendor advance above 80% of the order: a ratio between two fields of the
        document, which a domain cannot express."""
        self.rule.python_condition = 'record.partner_latitude > 0.8 * record.partner_longitude'
        self.big.partner_longitude = 70000     # 60000 > 56000
        self.small.partner_longitude = 1000    # 100 < 800
        self.assertTrue(self.Rule._match_rule(self.big, 'action_archive'))
        self.assertFalse(self.Rule._match_rule(self.small, 'action_archive'))

    def test_domain_and_condition_both_apply(self):
        self.rule.domain = "[('is_company', '=', True)]"
        self.assertFalse(self.Rule._match_rule(self.big, 'action_archive'))
        self.big.is_company = True
        self.assertTrue(self.Rule._match_rule(self.big, 'action_archive'))

    def test_invalid_condition_refused(self):
        with self.assertRaises(ValidationError):
            self.rule.python_condition = 'amount >'

    def test_failing_condition_blocks_with_clear_message(self):
        self.rule.python_condition = 'record.no_such_field > 1'
        with self.assertRaisesRegex(UserError, 'Archive partners'):
            self._click(self.big)

    def test_document_amount_auto_detected(self):
        """Without an amount field the usual totals are used (none on partners)."""
        self.rule.amount_field_path = False
        self.assertEqual(self.rule._get_document_amount(self.big), 0.0)
        self.rule.amount_field_path = 'partner_latitude'
        self.assertEqual(self.rule._get_document_amount(self.big), 60000)

    def test_amount_field_must_belong_to_model(self):
        with self.assertRaises(ValidationError):
            self.rule.amount_field_path = 'login'


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestDelegation(MatrixCommon, TransactionCase):
    """CEO absent: up to 2 lakh goes to the AGM, above to the Sr. GM."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_matrix()
        cls.rule = cls._make_rule(amount_field_path='partner_latitude')
        today = date.today()
        Delegation = cls.env['dynamic.approval.delegation']
        cls.to_agm = Delegation.create({
            'user_id': cls.ceo.id, 'delegate_id': cls.agm.id,
            'date_from': today - timedelta(days=1), 'date_to': today + timedelta(days=3),
            'amount_to': 200000,
        })
        cls.to_sr_gm = Delegation.create({
            'user_id': cls.ceo.id, 'delegate_id': cls.sr_gm.id,
            'date_from': today - timedelta(days=1), 'date_to': today + timedelta(days=3),
            'amount_from': 200000.01,
        })

    def _pending_approvers(self, amount):
        partner = self.env['res.partner'].create({'name': 'P', 'partner_latitude': amount})
        self._click(partner)
        return self._request(partner).current_approver_ids

    def test_small_amount_goes_to_agm(self):
        self.assertEqual(self._pending_approvers(150000), self.ceo | self.agm)

    def test_big_amount_goes_to_sr_gm(self):
        self.assertEqual(self._pending_approvers(250000), self.ceo | self.sr_gm)

    def test_delegate_can_approve(self):
        partner = self.env['res.partner'].create({'name': 'P', 'partner_latitude': 1000})
        self._click(partner)
        request = self._request(partner)
        request.with_user(self.agm).action_approve()
        self.assertEqual(request.state, 'approved')
        self.assertEqual(request.line_ids.user_id, self.agm)

    def test_expired_delegation_ignored(self):
        self.to_agm.write({'date_from': date.today() - timedelta(days=10),
                           'date_to': date.today() - timedelta(days=5)})
        self.assertEqual(self._pending_approvers(1000), self.ceo)

    def test_delegation_limited_to_rules(self):
        other = self._make_rule(name='Other rule', method_name='action_unarchive')
        self.to_agm.rule_ids = other
        self.assertEqual(self._pending_approvers(1000), self.ceo)

    def test_delegation_checks(self):
        Delegation = self.env['dynamic.approval.delegation']
        with self.assertRaises(ValidationError):
            Delegation.create({'user_id': self.ceo.id, 'delegate_id': self.ceo.id,
                               'date_from': date.today(), 'date_to': date.today()})
        with self.assertRaises(ValidationError):
            Delegation.create({'user_id': self.ceo.id, 'delegate_id': self.agm.id,
                               'date_from': date.today(),
                               'date_to': date.today() - timedelta(days=1)})
        with self.assertRaises(ValidationError):
            Delegation.create({'user_id': self.ceo.id, 'delegate_id': self.agm.id,
                               'date_from': date.today(), 'date_to': date.today(),
                               'amount_from': 500, 'amount_to': 100})


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestRequesterManager(MatrixCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_matrix()
        if 'hr.employee' not in cls.env:
            return
        Employee = cls.env['hr.employee']
        cls.manager = cls.env['res.users'].create({
            'name': 'Line Manager', 'login': 'mx_line_manager',
            'group_ids': [Command.set(cls.env.ref('base.group_user').ids)]})
        cls.head = cls.env['res.users'].create({
            'name': 'Dept Head', 'login': 'mx_dept_head',
            'group_ids': [Command.set(cls.env.ref('base.group_user').ids)]})
        manager_emp = Employee.create({'name': 'Line Manager', 'user_id': cls.manager.id})
        head_emp = Employee.create({'name': 'Dept Head', 'user_id': cls.head.id})
        department = cls.env['hr.department'].create({'name': 'SCM',
                                                       'manager_id': head_emp.id})
        Employee.create({'name': 'Requester', 'user_id': cls.requester.id,
                         'parent_id': manager_emp.id, 'department_id': department.id})
        cls.partner = cls.env['res.partner'].create({'name': 'P'})

    def setUp(self):
        super().setUp()
        if 'hr.employee' not in self.env:
            self.skipTest('hr is not installed')

    def _first_approvers(self, requester_approver):
        self._make_rule(level_ids=[Command.create({
            'name': 'Recommend', 'requester_approver': requester_approver})])
        self._click(self.partner)
        return self._request(self.partner).current_approver_ids

    def test_requester_manager(self):
        self.assertEqual(self._first_approvers('manager'), self.manager)

    def test_department_manager(self):
        self.assertEqual(self._first_approvers('department_manager'), self.head)

    def test_level_without_fixed_approvers_allowed(self):
        rule = self._make_rule(level_ids=[Command.create({
            'name': 'Recommend', 'requester_approver': 'manager'})])
        self.assertTrue(rule.level_ids)

    def test_requester_without_manager_is_refused(self):
        self.requester.employee_ids.parent_id = False
        with self.assertRaisesRegex(UserError, 'Nobody can approve'):
            self._first_approvers('manager')


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestCodeCalls(MatrixCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_matrix()
        cls.partner = cls.env['res.partner'].create({'name': 'Coded'})

    def _guarded_rule(self, **vals):
        rule = self._make_rule(check_code_calls=True, **vals)
        # patches live on the registry class: remove them before the rollback
        self.addCleanup(self.Rule._update_registry)
        self.addCleanup(rule.write, {'active': False})
        return rule

    def test_code_call_blocked_until_approved(self):
        self._guarded_rule()
        with self.assertRaisesRegex(UserError, 'needs approval'):
            self.partner.with_user(self.requester).action_archive()
        self.assertTrue(self.partner.active)

    def test_code_call_runs_once_approved(self):
        self._guarded_rule()
        self._click(self.partner)
        request = self._request(self.partner)
        request.with_user(self.ceo).action_approve()
        self.partner.with_user(self.requester).action_archive()
        self.assertFalse(self.partner.active)
        self.assertEqual(request.state, 'done')

    def test_code_call_free_without_switch(self):
        rule = self._make_rule()
        self.addCleanup(self.Rule._update_registry)
        self.addCleanup(rule.write, {'active': False})
        self.partner.with_user(self.requester).action_archive()
        self.assertFalse(self.partner.active)

    def test_condition_respected_on_code_call(self):
        self._guarded_rule(domain="[('is_company', '=', True)]")
        self.partner.with_user(self.requester).action_archive()
        self.assertFalse(self.partner.active)

    def test_ui_checked_click_not_checked_twice(self):
        """The web client already checked the click: the patched method lets it run."""
        self._guarded_rule()
        other = self.env['res.partner'].create({'name': 'Not clicked'})
        marker = {CODE_CALL_MARKER: ('res.partner', 'action_archive', tuple(self.partner.ids))}
        self.partner.with_user(self.requester).with_context(**marker).action_archive()
        self.assertFalse(self.partner.active)
        # only the ids the web client checked are let through
        with self.assertRaisesRegex(UserError, 'needs approval'):
            other.with_user(self.requester).with_context(**marker).action_archive()

    def test_switch_off_removes_guard(self):
        rule = self._guarded_rule()
        rule.check_code_calls = False
        self.partner.with_user(self.requester).action_archive()
        self.assertFalse(self.partner.active)


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_integration')
class TestBudgetCondition(TransactionCase):
    """'Above BP' rows: purchase orders over the open budget of their analytic
    account need approval."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        if 'budget.line' not in cls.env or 'purchase.order' not in cls.env:
            return
        project_plan, _others = cls.env['account.analytic.plan']._get_all_plans()
        cls.account = cls.env['account.analytic.account'].create(
            {'name': 'IT OpEx', 'plan_id': project_plan.id})
        cls.no_budget_account = cls.env['account.analytic.account'].create(
            {'name': 'No budget', 'plan_id': project_plan.id})
        today = date.today()
        budget = cls.env['budget.analytic'].create({
            'name': 'BP 2026', 'budget_type': 'expense',
            'date_from': today.replace(month=1, day=1),
            'date_to': today.replace(month=12, day=31),
            'budget_line_ids': [Command.create({
                project_plan._column_name(): cls.account.id, 'budget_amount': 1000})],
        })
        budget.action_budget_confirm()
        cls.vendor = cls.env['res.partner'].create({'name': 'Vendor'})
        cls.product = cls.env['product.product'].create({'name': 'Toner', 'type': 'consu'})
        cls.rule = cls.env['dynamic.approval.rule'].create({
            'name': 'PO above BP',
            'model_id': cls.env['ir.model']._get('purchase.order').id,
            'method_name': 'button_confirm',
            'python_condition': 'budget_exceeded()',
            'level_ids': [Command.create({'name': 'CEO',
                                          'user_ids': cls.env.ref('base.user_admin').ids})],
        })

    def setUp(self):
        super().setUp()
        if 'budget.line' not in self.env or 'purchase.order' not in self.env:
            self.skipTest('account_budget / purchase are not installed')

    def _po(self, price, account=None):
        line_vals = {
            'product_id': self.product.id, 'product_qty': 1, 'price_unit': price,
            'tax_ids': [Command.clear()],
            'analytic_distribution': {str((account or self.account).id): 100},
        }
        if 'purchase_request_lines' in self.env['purchase.order.line']._fields:
            # isl_purchase: an order is confirmed only from a purchase request
            request = self.env['purchase.request'].create({
                'vendor_id': self.vendor.id,
                'line_ids': [Command.create({'product_id': self.product.id,
                                             'product_qty': 1, 'unit_price': price})],
            })
            line_vals['purchase_request_lines'] = [Command.link(request.line_ids.id)]
        return self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'order_line': [Command.create(line_vals)],
        })

    def test_within_budget(self):
        self.assertFalse(self.rule._budget_exceeded(self._po(500)))

    def test_above_budget(self):
        self.assertTrue(self.rule._budget_exceeded(self._po(1500)))

    def test_committed_orders_use_the_budget(self):
        self._po(800).button_confirm()
        self.assertTrue(self.rule._budget_exceeded(self._po(300)))

    def test_missing_budget(self):
        po = self._po(10, self.no_budget_account)
        self.assertFalse(self.rule._budget_exceeded(po))
        self.assertTrue(self.rule._budget_exceeded(po, missing_is_exceeded=True))

    def test_rule_uses_budget_condition(self):
        Rule = self.env['dynamic.approval.rule']
        self.assertTrue(Rule._match_rule(self._po(1500), 'button_confirm'))
        self.assertFalse(Rule._match_rule(self._po(500), 'button_confirm'))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_integration')
class TestZessDocuments(TransactionCase):
    """Rules on the Zess documents themselves (isl_purchase): purchase request limit,
    budget and the purchase order confirm that isl_purchase overrides."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        if 'purchase.request' not in cls.env or 'budget.line' not in cls.env:
            return
        project_plan, _others = cls.env['account.analytic.plan']._get_all_plans()
        cls.account = cls.env['account.analytic.account'].create(
            {'name': 'MRO Elec', 'plan_id': project_plan.id})
        today = date.today()
        cls.env['budget.analytic'].create({
            'name': 'BP MRO', 'budget_type': 'expense',
            'date_from': today.replace(month=1, day=1),
            'date_to': today.replace(month=12, day=31),
            'budget_line_ids': [Command.create({
                project_plan._column_name(): cls.account.id, 'budget_amount': 1000})],
        }).action_budget_confirm()
        cls.vendor = cls.env['res.partner'].create({'name': 'Zess Vendor'})
        cls.product = cls.env['product.product'].create({'name': 'Bearing', 'type': 'consu'})
        cls.requester = new_test_user(
            cls.env, login='mx_pr_requester',
            groups='base.group_user,isl_purchase.group_purchase_request_user')
        cls.ceo = new_test_user(cls.env, login='mx_pr_ceo', groups='base.group_user')
        cls.Rule = cls.env['dynamic.approval.rule']
        cls.rule = cls.Rule.create({
            'name': 'PUR above 50,000',
            'model_id': cls.env['ir.model']._get('purchase.request').id,
            'method_name': 'action_confirm',
            'button_label': 'Confirm',
            'python_condition': 'amount > 50000',
            'level_ids': [Command.create({'name': 'CEO', 'user_ids': cls.ceo.ids})],
        })

    def setUp(self):
        super().setUp()
        if 'purchase.request' not in self.env or 'budget.line' not in self.env:
            self.skipTest('isl_purchase / account_budget are not installed')

    def _purchase_request(self, qty, price, account=None):
        line = {'product_id': self.product.id, 'product_qty': qty, 'unit_price': price}
        if account:
            line['analytic_distribution'] = {str(account.id): 100}
        return self.env['purchase.request'].with_user(self.requester).create({
            'vendor_id': self.vendor.id, 'line_ids': [Command.create(line)]})

    def _approval(self, record):
        return self.env['dynamic.approval.request'].search(
            [('res_model', '=', record._name), ('res_id', '=', record.id)], limit=1)

    def test_request_amount_is_its_total(self):
        self.assertEqual(self.rule._get_document_amount(self._purchase_request(10, 6000)),
                         60000)

    def test_request_above_limit_needs_approval(self):
        self.assertTrue(self.Rule._match_rule(self._purchase_request(10, 6000),
                                              'action_confirm'))
        self.assertFalse(self.Rule._match_rule(self._purchase_request(10, 100),
                                               'action_confirm'))

    def test_request_budget_uses_line_prices(self):
        self.assertTrue(self.rule._budget_exceeded(
            self._purchase_request(2, 800, self.account)))
        self.assertFalse(self.rule._budget_exceeded(
            self._purchase_request(2, 400, self.account)))

    def test_request_workflow_continues_after_approval(self):
        request = self._purchase_request(10, 6000)
        Rule = self.Rule.with_user(self.requester)
        allowed, _approved, notification = Rule._approval_check(
            'purchase.request', 'action_confirm', request.ids, {})
        self.assertFalse(allowed)
        self.assertTrue(notification)
        self.assertEqual(request.state, 'draft')
        approval = self._approval(request)
        approval.with_user(self.ceo).action_approve()
        allowed, approved, _notification = Rule._approval_check(
            'purchase.request', 'action_confirm', request.ids, {})
        self.assertEqual(allowed, request.ids)
        request.with_user(self.requester).action_confirm()
        approved._mark_done()
        self.assertEqual(request.state, 'approved')
        self.assertEqual(approval.state, 'done')

    def test_po_confirm_override_guarded_from_code(self):
        """isl_purchase overrides button_confirm: the guard wraps the whole chain."""
        rule = self.Rule.create({
            'name': 'PO issue', 'model_id': self.env['ir.model']._get('purchase.order').id,
            'method_name': 'button_confirm', 'check_code_calls': True,
            'level_ids': [Command.create({'name': 'Head of SCM', 'user_ids': self.ceo.ids})],
        })
        self.addCleanup(self.Rule._update_registry)
        self.addCleanup(rule.write, {'active': False})
        request = self._purchase_request(1, 500)
        order = self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'order_line': [Command.create({
                'product_id': self.product.id, 'product_qty': 1, 'price_unit': 500,
                'purchase_request_lines': [Command.link(request.line_ids.id)]})],
        })
        with self.assertRaisesRegex(UserError, 'needs approval'):
            order.button_confirm()
        self.assertEqual(order.state, 'draft')
        self.Rule._approval_check('purchase.order', 'button_confirm', order.ids, {})
        approval = self._approval(order)
        approval.with_user(self.ceo).action_approve()
        order.button_confirm()
        self.assertEqual(order.state, 'purchase')
        self.assertEqual(approval.state, 'done')


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_regression')
class TestMatrixRegressions(MatrixCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_matrix()

    def test_plain_rule_unchanged(self):
        """Rules without the new options behave as before."""
        rule = self._make_rule()
        partner = self.env['res.partner'].create({'name': 'Plain'})
        self.assertEqual(self.Rule._match_rule(partner, 'action_archive'), rule)
        self._click(partner)
        self.assertEqual(self._request(partner).current_approver_ids, self.ceo)

    def test_level_needs_some_approver(self):
        with self.assertRaises(ValidationError):
            self._make_rule(level_ids=[Command.create({'name': 'Empty'})])
