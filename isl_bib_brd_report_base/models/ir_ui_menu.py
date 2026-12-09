from odoo import api, models

MODULE = 'isl_bib_brd_report_base'

# section xmlid (in this module) -> (xmlid that tells the department report module is installed,
#                                     access groups of the app's own Reporting menu)
SECTIONS = {
    'isl_menu_brd_inventory': ('isl_bib_inventory_report_v2.isl_action_stock_report_aging',
                               ['stock.group_stock_manager']),
    'isl_menu_brd_sales': ('isl_bib_sales_report.isl_action_sales_comparison_report',
                           ['sales_team.group_sale_manager']),
    'isl_menu_brd_purchase': ('isl_bib_purchase_report.isl_action_purchase_comparison_report',
                              ['purchase.group_purchase_manager']),
    'isl_menu_brd_accounting': ('isl_bib_account_report.isl_action_department_pl',
                                ['account.group_account_readonly', 'account.group_account_basic']),
}

# BRD Report List: (menu xmlid in this module, section, number shown, report name, action xmlid)
REPORTS = [
    ('isl_menu_brd_01', 'isl_menu_brd_inventory', '01', "Inventory Aging Summary", 'isl_bib_inventory_report_v2.isl_action_stock_report_aging'),
    ('isl_menu_brd_02', 'isl_menu_brd_inventory', '02', "Product Movement Report", 'isl_bib_inventory_report_v2.isl_action_stock_report_movement'),
    ('isl_menu_brd_03', 'isl_menu_brd_inventory', '03', "Product Stock Status", 'isl_bib_inventory_report_v2.isl_action_stock_report_status'),
    ('isl_menu_brd_04', 'isl_menu_brd_inventory', '04', "Product Warehouse Stay / Dwell Time", 'isl_bib_inventory_report_v2.isl_action_stock_report_dwell'),
    ('isl_menu_brd_11', 'isl_menu_brd_inventory', '11', "Inventory Cost Summary", 'isl_bib_inventory_report_v2.isl_action_stock_report_cost_summary'),
    ('isl_menu_brd_12', 'isl_menu_brd_inventory', '12', "Item Costing", 'isl_bib_inventory_report_v2.isl_action_stock_report_item_costing'),
    ('isl_menu_brd_13', 'isl_menu_brd_inventory', '13', "Locator Stock List", 'isl_bib_inventory_report_v2.isl_action_stock_report_locator'),
    ('isl_menu_brd_14', 'isl_menu_brd_inventory', '14', "Product Register", 'isl_bib_inventory_report_v2.isl_action_stock_report_register'),
    ('isl_menu_brd_15', 'isl_menu_brd_inventory', '15', "Products Aging Summary", 'isl_bib_inventory_report_v2.isl_action_stock_report_product_aging'),
    ('isl_menu_brd_16', 'isl_menu_brd_inventory', '16', "Products List by Category / Group", 'isl_bib_inventory_report_v2.isl_action_stock_report_product_list'),
    ('isl_menu_brd_17', 'isl_menu_brd_inventory', '17', "Warehouse Register", 'isl_bib_inventory_report_v2.isl_action_stock_report_warehouse_register'),
    ('isl_menu_brd_24', 'isl_menu_brd_inventory', '24', "Stock on Hand", 'isl_bib_inventory_report_v2.isl_action_stock_on_hand'),
    ('isl_menu_brd_25', 'isl_menu_brd_inventory', '25', "Location-wise Stock", 'isl_bib_inventory_report_v2.isl_action_location_stock'),
    ('isl_menu_brd_26', 'isl_menu_brd_inventory', '26', "Lot / Batch Stock", 'isl_bib_inventory_report_v2.isl_action_stock_report_lot'),
    ('isl_menu_brd_27', 'isl_menu_brd_inventory', '27', "Stock Movement", 'isl_bib_inventory_report_v2.isl_action_stock_movement'),
    ('isl_menu_brd_28', 'isl_menu_brd_inventory', '28', "Inventory Valuation", 'isl_bib_inventory_report_v2.isl_action_valuation'),
    ('isl_menu_brd_29', 'isl_menu_brd_inventory', '29', "Inventory Adjustment", 'isl_bib_inventory_report_v2.isl_action_adjustment'),
    ('isl_menu_brd_05', 'isl_menu_brd_sales', '05', "Customer - Gross to Net Sales Summary", 'isl_bib_sales_report.isl_action_gross_net'),
    ('isl_menu_brd_06', 'isl_menu_brd_sales', '06', "Customer - Net Sales Margin Summary", 'isl_bib_sales_report.isl_action_customer_margin'),
    ('isl_menu_brd_07', 'isl_menu_brd_sales', '07', "Product - Net Sales Margin Summary", 'isl_bib_sales_report.isl_action_product_margin'),
    ('isl_menu_brd_18', 'isl_menu_brd_sales', '18', "Periodical Sales Comparison", 'isl_bib_sales_report.isl_action_sales_comparison_report'),
    ('isl_menu_brd_19', 'isl_menu_brd_sales', '19', "Product Sales Details", 'isl_bib_sales_report.isl_action_product_details'),
    ('isl_menu_brd_30', 'isl_menu_brd_sales', '30', "Sales Analysis", 'isl_bib_sales_report.isl_action_sales_analysis_report'),
    ('isl_menu_brd_09', 'isl_menu_brd_purchase', '09', "Product Purchase Details", 'isl_bib_purchase_report.isl_action_details'),
    ('isl_menu_brd_10', 'isl_menu_brd_purchase', '10', "Periodical Purchase Comparison", 'isl_bib_purchase_report.isl_action_purchase_comparison_report'),
    ('isl_menu_brd_10_price', 'isl_menu_brd_purchase', '10', "SKU Purchase Price History (First / Last / Average)", 'isl_bib_purchase_report.isl_action_price'),
    ('isl_menu_brd_23', 'isl_menu_brd_purchase', '23', "Purchase Analysis", 'isl_bib_purchase_report.isl_action_analysis'),
    ('isl_menu_brd_08', 'isl_menu_brd_accounting', '08', "Department-wise Profit & Loss", 'isl_bib_account_report.isl_action_department_pl'),
    ('isl_menu_brd_20', 'isl_menu_brd_accounting', '20', "Cash Flow Statement", 'account_reports.action_account_report_cs'),
    ('isl_menu_brd_21', 'isl_menu_brd_accounting', '21', "Analytic Analysis", 'account.action_analytic_reporting'),
    ('isl_menu_brd_22', 'isl_menu_brd_accounting', '22', "Budget vs Actual", 'isl_bib_account_report.isl_action_budget_vs_actual'),
    ('isl_menu_brd_31', 'isl_menu_brd_accounting', '31', "Balance Sheet", 'account_reports.action_account_report_bs'),
    ('isl_menu_brd_32', 'isl_menu_brd_accounting', '32', "Profit & Loss", 'account_reports.action_account_report_pl'),
    ('isl_menu_brd_33', 'isl_menu_brd_accounting', '33', "Trial Balance", 'account_reports.action_account_report_coa'),
    ('isl_menu_brd_34', 'isl_menu_brd_accounting', '34', "General Ledger", 'account_reports.action_account_report_general_ledger'),
    ('isl_menu_brd_35', 'isl_menu_brd_accounting', '35', "Partner Ledger", 'account_reports.action_account_report_partner_ledger'),
    ('isl_menu_brd_36', 'isl_menu_brd_accounting', '36', "Aged Receivable", 'account_reports.action_account_report_ar'),
    ('isl_menu_brd_37', 'isl_menu_brd_accounting', '37', "Aged Payable", 'account_reports.action_account_report_ap'),
    # Odoo's own report for a BRD number, kept next to the BRD report of the same number
    ('isl_menu_brd_24_odoo', 'isl_menu_brd_inventory', '24', "Stock on Hand (Odoo)", 'stock.action_product_stock_view'),
    ('isl_menu_brd_25_odoo', 'isl_menu_brd_inventory', '25', "Location-wise Stock (Odoo)", 'stock.action_view_quants'),
    ('isl_menu_brd_26_odoo', 'isl_menu_brd_inventory', '26', "Lot / Batch Stock (Odoo)", 'stock.action_production_lot_form'),
    ('isl_menu_brd_27_odoo', 'isl_menu_brd_inventory', '27', "Stock Movement (Odoo)", 'stock.stock_move_line_action'),
    ('isl_menu_brd_28_odoo', 'isl_menu_brd_inventory', '28', "Inventory Valuation (Odoo)", 'stock_account.action_report_stock_valuation'),
    ('isl_menu_brd_30_odoo', 'isl_menu_brd_sales', '30', "Sales Analysis (Odoo)", 'sale.action_order_report_all'),
    ('isl_menu_brd_23_odoo', 'isl_menu_brd_purchase', '23', "Purchase Analysis (Odoo)", 'purchase.action_purchase_order_report_all'),
]


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    def _register_hook(self):
        super()._register_hook()
        self._isl_brd_sync_menus()

    @api.model
    def _isl_brd_sync_menus(self):
        """Numbered BRD Report List menus of the BRD Reports app, for the department report modules installed.

        The department modules do not depend on this module: their reports always stay in the Reporting menu
        of their own app. This app only adds numbered shortcuts, kept in sync whenever the registry loads
        (after installing or uninstalling a module); uninstalling this module removes them, nothing else.
        """
        env = self.env(su=True)
        sections = {xmlid: env.ref(f'{MODULE}.{xmlid}', raise_if_not_found=False) for xmlid in SECTIONS}
        if not all(sections.values()):
            return  # this module's own data is not loaded yet
        installed = set()
        for xmlid, (marker, group_xmlids) in SECTIONS.items():
            if not env.ref(marker, raise_if_not_found=False):
                continue
            installed.add(xmlid)
            groups = env['res.groups'].browse(
                group.id for group in (env.ref(g, raise_if_not_found=False) for g in group_xmlids) if group)
            if groups and sections[xmlid].group_ids != groups:
                sections[xmlid].group_ids = groups
        sequences = {}
        for xmlid, section, number, name, action_xmlid in REPORTS:
            sequences[section] = sequences.get(section, 0) + 1
            menu = env.ref(f'{MODULE}.{xmlid}', raise_if_not_found=False)
            action = env.ref(action_xmlid, raise_if_not_found=False) if section in installed else None
            if not action:
                if menu:
                    menu.unlink()
                    env['ir.model.data'].search([('module', '=', MODULE), ('name', '=', xmlid)]).unlink()
                continue
            vals = {'name': f"{number} {name}", 'parent_id': sections[section].id,
                    'sequence': sequences[section], 'action': f'{action._name},{action.id}'}
            if not menu:
                menu = env['ir.ui.menu'].create(vals)
                env['ir.model.data'].create({'module': MODULE, 'name': xmlid, 'model': 'ir.ui.menu',
                                             'res_id': menu.id, 'noupdate': True})
            elif (menu.name, menu.parent_id.id, menu.sequence, menu.action) != (
                    vals['name'], vals['parent_id'], vals['sequence'], action):
                menu.write(vals)
