def migrate(cr, version):
    """Inventory reports moved to isl_bib_inventory_report: drop the tables of the removed report wizard."""
    cr.execute("DROP TABLE IF EXISTS isl_stock_report_line")
    cr.execute("DROP TABLE IF EXISTS isl_stock_report_product_product_rel")
    cr.execute("DROP TABLE IF EXISTS isl_stock_report_stock_warehouse_rel")
    cr.execute("DROP TABLE IF EXISTS isl_stock_report")
