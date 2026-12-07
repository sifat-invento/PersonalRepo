from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Create an Employees department for each old Customer Department (same name) and
    set it on the customers."""
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'res_partner' AND column_name = 'isl_customer_department_legacy_id'
    """)
    if not cr.fetchone():
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Department = env['hr.department'].with_context(active_test=False)
    cr.execute("SELECT id, name->>'en_US' FROM isl_customer_department")
    for legacy_id, name in cr.fetchall():
        department = Department.search([('name', '=', name)], limit=1) or Department.create({'name': name})
        cr.execute("""
            UPDATE res_partner SET isl_customer_department_id = %s
             WHERE isl_customer_department_legacy_id = %s
        """, (department.id, legacy_id))
    env['res.partner'].invalidate_model(['isl_customer_department_id'])
    cr.execute("ALTER TABLE res_partner DROP COLUMN isl_customer_department_legacy_id CASCADE")
