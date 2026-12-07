from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

RULE_CLASS = 'odoo.addons.dynamic_approval_state.models.dynamic_approval_rule.DynamicApprovalRule'


class SimpleConditionCommon(TransactionCase):
    """Partner rule whose document amount is partner_latitude (a float field)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})
        cls.approver = new_test_user(cls.env, 'dyn_simple_approver')
        cls.rule = cls.env['dynamic.approval.rule'].create({
            'name': 'Archive partners',
            'model_id': cls.env['ir.model']._get('res.partner').id,
            'method_name': 'action_archive',
            'amount_field_path': 'partner_latitude',
            'level_ids': [Command.create({'name': 'L1', 'user_ids': cls.approver.ids})],
        })
        Partner = cls.env['res.partner']
        cls.p_50000 = Partner.create({'name': 'Exactly 50000', 'partner_latitude': 50000})
        cls.p_50001 = Partner.create({'name': 'Over 50000', 'partner_latitude': 50001})
        cls.p_10000 = Partner.create({'name': 'Small', 'partner_latitude': 10000})

    def applies(self, record, over_budget=False):
        with patch(RULE_CLASS + '._budget_exceeded', return_value=over_budget):
            return bool(self.rule._eval_condition(record))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestAmountRange(SimpleConditionCommon):

    def test_no_limits_always_applies(self):
        self.assertTrue(self.applies(self.p_10000))

    def test_more_than_is_strict(self):
        self.rule.amount_min = 50000
        self.assertFalse(self.applies(self.p_50000))
        self.assertTrue(self.applies(self.p_50001))

    def test_up_to_is_inclusive(self):
        self.rule.amount_max = 50000
        self.assertTrue(self.applies(self.p_50000))
        self.assertFalse(self.applies(self.p_50001))

    def test_range(self):
        self.rule.write({'amount_min': 20000, 'amount_max': 50000})
        self.assertFalse(self.applies(self.p_10000))
        self.assertTrue(self.applies(self.p_50000))
        self.assertFalse(self.applies(self.p_50001))

    def test_up_to_below_more_than_is_refused(self):
        with self.assertRaises(ValidationError):
            self.rule.write({'amount_min': 50000, 'amount_max': 20000})

    def test_negative_limit_is_refused(self):
        with self.assertRaises(ValidationError):
            self.rule.amount_min = -1


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestBudgetCheck(SimpleConditionCommon):

    def test_also_when_over_budget(self):
        self.rule.write({'amount_min': 50000, 'budget_check': 'or_over'})
        self.assertTrue(self.applies(self.p_50001, over_budget=False))
        self.assertTrue(self.applies(self.p_10000, over_budget=True))
        self.assertFalse(self.applies(self.p_10000, over_budget=False))

    def test_only_when_over_budget(self):
        self.rule.write({'amount_min': 5000, 'budget_check': 'only_over'})
        self.assertTrue(self.applies(self.p_10000, over_budget=True))
        self.assertFalse(self.applies(self.p_10000, over_budget=False))

    def test_only_when_within_budget(self):
        self.rule.write({'amount_min': 5000, 'amount_max': 25000, 'budget_check': 'only_within'})
        self.assertTrue(self.applies(self.p_10000, over_budget=False))
        self.assertFalse(self.applies(self.p_10000, over_budget=True))
        self.assertFalse(self.applies(self.p_50001, over_budget=False))

    def test_not_checked_ignores_budget(self):
        self.rule.amount_max = 50000
        self.assertTrue(self.applies(self.p_10000, over_budget=True))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestAmountFieldPath(SimpleConditionCommon):

    def test_path_through_relation(self):
        child = self.env['res.partner'].create({'name': 'Child', 'parent_id': self.p_50001.id})
        self.rule.write({'amount_field_path': 'parent_id.partner_latitude', 'amount_min': 50000})
        self.assertEqual(self.rule._get_document_amount(child), 50001)
        self.assertTrue(self.applies(child))

    def test_empty_path_uses_usual_total(self):
        self.rule.amount_field_path = False
        self.assertEqual(self.rule._get_document_amount(self.p_10000), 0.0)

    def test_path_must_end_on_number(self):
        with self.assertRaises(ValidationError):
            self.rule.amount_field_path = 'parent_id.name'

    def test_unknown_path_is_refused(self):
        with self.assertRaises(ValidationError):
            self.rule.amount_field_path = 'no_such_field'


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestPythonConditionLocked(SimpleConditionCommon):
    """The Python condition is for Settings administrators only and cannot reach env."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = new_test_user(
            cls.env, 'dyn_simple_manager',
            groups='base.group_user,dynamic_approval_state.group_dynamic_approval_manager')

    def test_manager_cannot_write_python(self):
        with self.assertRaises(AccessError):
            self.rule.with_user(self.manager).write({'python_condition': 'True'})

    def test_manager_cannot_read_python(self):
        with self.assertRaises(AccessError):
            self.rule.with_user(self.manager).read(['python_condition'])

    def test_manager_can_set_simple_fields(self):
        self.rule.with_user(self.manager).write({
            'amount_min': 1000, 'budget_check': 'or_over', 'amount_field_path': 'partner_latitude'})
        self.assertEqual(self.rule.amount_min, 1000)

    def test_manager_matching_still_uses_admin_python(self):
        self.rule.python_condition = 'record.partner_latitude > 20000'
        Rule = self.env['dynamic.approval.rule'].with_user(self.manager)
        self.assertFalse(Rule._match_rule(self.p_10000, 'action_archive'))
        self.assertEqual(Rule._match_rule(self.p_50001, 'action_archive'), self.rule)

    def test_python_has_no_env(self):
        self.rule.python_condition = "env['res.users']"
        with self.assertRaises(UserError):
            self.rule._eval_condition(self.p_10000)

    def test_python_combined_with_simple_fields(self):
        self.rule.write({'amount_min': 20000, 'python_condition': "record.name != 'Over 50000'"})
        self.assertFalse(self.applies(self.p_50001))
        self.assertTrue(self.applies(self.p_50000))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_regression')
class TestPythonToSimple(SimpleConditionCommon):
    """Upgrade path: Python conditions written before 19.0.1.9.0 become simple fields."""

    def convert(self, expr):
        return self.env['dynamic.approval.rule']._simple_vals_from_python(expr)

    def test_known_patterns(self):
        self.assertEqual(self.convert('amount > 50000 or budget_exceeded()'),
                         {'amount_min': 50000.0, 'budget_check': 'or_over'})
        self.assertEqual(self.convert('amount <= 50000'), {'amount_max': 50000.0})
        self.assertEqual(self.convert('budget_exceeded()'), {'budget_check': 'only_over'})
        self.assertEqual(self.convert('record.winner_order_id.amount_total_cc > 20000'),
                         {'amount_field_path': 'winner_order_id.amount_total_cc',
                          'amount_min': 20000.0})
        self.assertEqual(self.convert(' amount > 1,000 '), {'amount_min': 1000.0})

    def test_other_code_is_kept(self):
        self.assertIsNone(self.convert('record.amount > 0.8 * record.order_id.amount_total'))
        self.assertIsNone(self.convert("env['res.users']"))

    def test_convert_rules(self):
        self.rule.write({'amount_field_path': False,
                         'python_condition': 'record.partner_latitude > 20000'})
        self.rule._convert_python_conditions()
        self.assertFalse(self.rule.python_condition)
        self.assertEqual((self.rule.amount_field_path, self.rule.amount_min),
                         ('partner_latitude', 20000))
        self.assertFalse(self.applies(self.p_10000))
        self.assertTrue(self.applies(self.p_50000))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_smoke')
class TestSimpleConditionSmoke(TransactionCase):

    def test_form_shows_simple_fields(self):
        view = self.env.ref('dynamic_approval_state.view_dynamic_approval_rule_form')
        arch = self.env['dynamic.approval.rule'].get_view(view.id, 'form')['arch']
        for name in ('amount_min', 'amount_max', 'budget_check', 'amount_field_path'):
            self.assertIn(f'name="{name}"', arch)
        self.assertIn('widget="field_selector"', arch)

    def test_manager_form_hides_python(self):
        manager = new_test_user(
            self.env, 'dyn_simple_manager2',
            groups='base.group_user,dynamic_approval_state.group_dynamic_approval_manager')
        view = self.env.ref('dynamic_approval_state.view_dynamic_approval_rule_form')
        arch = self.env['dynamic.approval.rule'].with_user(manager).get_view(view.id, 'form')['arch']
        self.assertNotIn('name="python_condition"', arch)
