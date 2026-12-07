from odoo import api, models
from odoo.exceptions import UserError


class AccountReport(models.Model):
    _inherit = 'account.report'

    @api.model
    def _isl_brd_profit_and_loss_action(self, name, options):
        """The standard Profit and Loss, opened with the given filters preselected."""
        action = self.env['ir.actions.actions']._for_xml_id('account_reports.action_account_report_pl')
        action.pop('path', None)
        action.update(name=name, params={'options': options, 'ignore_session': True})
        return action

    @api.model
    def isl_brd_action_department_pl(self):
        """BRD report #8 (ACC-BR-047): Profit and Loss with one column per department of the Department analytic plan."""
        plan = self.env['account.analytic.plan'].search([('name', 'ilike', 'department')], limit=1)
        if not plan:
            raise UserError(self.env._(
                "No analytic plan named \"Department\" was found. Create it in Accounting > Configuration > "
                "Analytic Plans, add one analytic account per department, and set it on the journal items."))
        return self._isl_brd_profit_and_loss_action(
            self.env._("Department-wise Profit & Loss"), {'analytic_plans_groupby': plan.ids})

    @api.model
    def isl_brd_action_budget_vs_actual(self):
        """BRD report #22 (ACC-FR-044): Profit and Loss next to the latest financial budget."""
        budget = self.env['account.report.budget'].search(
            [('company_id', '=', self.env.company.id)], order='id desc', limit=1)
        if not budget:
            raise UserError(self.env._(
                "No financial budget exists yet. Open Accounting > Reporting > Profit and Loss, "
                "use the Budget filter to create one, and enter the budget amounts."))
        return self._isl_brd_profit_and_loss_action(
            self.env._("Budget vs Actual"), {'budgets': [{'id': budget.id, 'selected': True}]})
