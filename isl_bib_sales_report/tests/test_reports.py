from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestSalesReports(TransactionCase):
    """BRD Sales reports in the BRD Reports app."""

    def test_reporting_menu(self):
        """The comparison report sits in the app's Reporting menu, without BRD number."""
        menu = self.env.ref('isl_bib_sales_report.isl_menu_sales_comparison')
        self.assertEqual(menu.parent_id, self.env.ref('sale.menu_sale_report'))
        self.assertTrue(menu.action.exists())
        self.assertFalse(menu.name[:2].isdigit(), menu.name)


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestSalesComparisonDates(TransactionCase):
    """MoM and YoY periods of the Periodical Sales Comparison."""

    def _dates(self, start, end):
        from odoo.addons.isl_bib_sales_report.models.sales_handlers import comparison_dates
        return comparison_dates({'date': {'date_from': start, 'date_to': end}})

    def test_month_mom_is_previous_month(self):
        d = self._dates('2026-11-01', '2026-11-30')
        self.assertEqual((str(d['pm_s']), str(d['pm_e'])), ('2026-10-01', '2026-10-31'))
        self.assertEqual((str(d['py_s']), str(d['py_e'])), ('2025-11-01', '2025-11-30'))

    def test_full_year_mom_is_previous_year_months(self):
        """A full-year range must not produce an inverted MoM range (Dec 1 - Nov 30)."""
        d = self._dates('2026-01-01', '2026-12-31')
        self.assertEqual((str(d['pm_s']), str(d['pm_e'])), ('2025-01-01', '2025-12-31'))

    def test_partial_range_mom_has_same_length(self):
        d = self._dates('2026-03-10', '2026-03-19')
        self.assertEqual((str(d['pm_s']), str(d['pm_e'])), ('2026-02-28', '2026-03-09'))


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestSalesComparisonMeasure(TransactionCase):
    """The Measure filter of the Periodical Sales Comparison shows the Qty or the Value columns."""

    def _labels(self, measure):
        report = self.env.ref('isl_bib_sales_report.isl_sales_report_sales_comparison')
        previous = {'date': {'mode': 'range', 'filter': 'custom', 'date_from': '2026-01-01', 'date_to': '2026-12-31'}}
        if measure:
            previous['isl_measure'] = measure
        options = report.get_options(previous)
        return [column.get('expression_label') for column in options['columns']]

    def test_measure_columns(self):
        all_labels = self._labels(None)
        self.assertEqual(set(all_labels), {'qty', 'value', 'py_qty', 'py_value', 'pm_value', 'yoy_pct', 'mom_pct'})
        self.assertEqual(set(self._labels('qty')), {'qty', 'py_qty'})
        self.assertEqual(set(self._labels('value')), {'value', 'py_value', 'pm_value', 'yoy_pct', 'mom_pct'})
        self.assertEqual(set(self._labels('both')), set(all_labels))
