from odoo import models

# Periodical Sales Comparison: the Sales Qty and Sales Value columns, shown per the Measure filter
COMPARISON_COLUMNS = {
    'qty': ['qty', 'py_qty'],
    'value': ['value', 'py_value', 'pm_value', 'yoy_pct', 'mom_pct'],
}


class AccountReport(models.Model):
    _inherit = 'account.report'

    def _init_options_columns(self, options, previous_options):
        super()._init_options_columns(options, previous_options)
        measure = previous_options.get('isl_measure')
        if measure in COMPARISON_COLUMNS and self.custom_handler_model_id.model == 'isl.sales.comparison.handler':
            labels = COMPARISON_COLUMNS[measure]
            options['columns'] = [col for col in options['columns'] if col.get('expression_label') in labels]
