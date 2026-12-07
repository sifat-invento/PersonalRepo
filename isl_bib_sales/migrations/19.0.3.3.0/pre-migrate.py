def migrate(cr, version):
    """Customer Department moved to hr.department: drop the stored copy on sales orders
    (recomputed from the customer). CASCADE drops the SQL reports, rebuilt on load."""
    cr.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'isl_customer_department'")
    if not cr.fetchone():
        return
    cr.execute("ALTER TABLE sale_order DROP COLUMN IF EXISTS isl_customer_department_id CASCADE")
