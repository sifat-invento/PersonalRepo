from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestAccountReports(TransactionCase):
    """BRD Accounting reports: Department-wise P&L, Budget vs Actual and the BRD Reports section."""

    def test_department_pl_needs_department_plan(self):
        Report = self.env['account.report']
        self.env['account.analytic.plan'].search([('name', 'ilike', 'department')]).name = 'Renamed Plan'
        with self.assertRaises(UserError):
            Report.isl_brd_action_department_pl()
        plan = self.env['account.analytic.plan'].create({'name': 'Department'})
        action = Report.isl_brd_action_department_pl()
        self.assertEqual(action['params']['options']['analytic_plans_groupby'], plan.ids)
        self.assertEqual(action['context'], self.env.ref('account_reports.action_account_report_pl').context)

    def test_budget_vs_actual_opens_latest_budget(self):
        Report = self.env['account.report']
        self.env['account.report.budget'].search([('company_id', '=', self.env.company.id)]).unlink()
        with self.assertRaises(UserError):
            Report.isl_brd_action_budget_vs_actual()
        budget = self.env['account.report.budget'].create({'name': 'FY Budget'})
        action = Report.isl_brd_action_budget_vs_actual()
        self.assertEqual(action['params']['options']['budgets'], [{'id': budget.id, 'selected': True}])

    def test_reporting_menus(self):
        """Department-wise P&L and Budget vs Actual sit in Accounting > Reporting > Management, without numbers."""
        management = self.env.ref('account.account_reports_management_menu')
        for xmlid in ('isl_menu_department_pl', 'isl_menu_budget_vs_actual'):
            menu = self.env.ref(f'isl_bib_account_report.{xmlid}')
            self.assertEqual(menu.parent_id, management)
            self.assertTrue(menu.action.exists())
            self.assertFalse(menu.name[:2].isdigit(), menu.name)
