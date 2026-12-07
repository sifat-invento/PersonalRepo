def migrate(cr, version):
    """Vendors no longer have a BIB Department (only the Employees departments remain):
    drop the tables left behind by the removed model."""
    cr.execute("DROP TABLE IF EXISTS isl_partner_bib_department_rel")
    cr.execute("DROP TABLE IF EXISTS isl_bib_department")
