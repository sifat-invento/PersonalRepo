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
