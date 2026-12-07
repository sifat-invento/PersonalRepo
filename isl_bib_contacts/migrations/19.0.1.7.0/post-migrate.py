def migrate(cr, version):
    """Customer PO Required moved from the Customer Department to the customer:
    customers of a department that required a PO keep requiring it."""
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'isl_customer_department' AND column_name = 'isl_po_required'
    """)
    if not cr.fetchone():
        return
    # Upgrading straight to 19.0.1.8.0: the old department link was set aside by its pre-migrate
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'res_partner' AND column_name = 'isl_customer_department_legacy_id'
    """)
    column = 'isl_customer_department_legacy_id' if cr.fetchone() else 'isl_customer_department_id'
    cr.execute(f"""
        UPDATE res_partner p
           SET isl_po_required = TRUE
          FROM isl_customer_department d
         WHERE p.{column} = d.id AND d.isl_po_required
    """)  # noqa: S608 - column name chosen above, not user input
    cr.execute("ALTER TABLE isl_customer_department DROP COLUMN isl_po_required")
