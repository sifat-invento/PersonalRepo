def migrate(cr, version):
    """Customer Department now uses the Employees app departments (hr.department):
    keep the old values aside so post-migrate can map them by name."""
    cr.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'isl_customer_department'")
    if not cr.fetchone():
        return
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'res_partner' AND column_name = 'isl_customer_department_id'
    """)
    if cr.fetchone():
        cr.execute("ALTER TABLE res_partner RENAME COLUMN isl_customer_department_id TO isl_customer_department_legacy_id")
