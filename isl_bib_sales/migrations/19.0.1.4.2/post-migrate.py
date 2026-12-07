def migrate(cr, version):
    """Rename the noupdate sequence of Partner Reported Sales (label and prefix)."""
    cr.execute("""
        UPDATE ir_sequence SET name = 'Partner Reported Sales', prefix = 'PRS/%(range_year)s/'
         WHERE code = 'isl.consignment.sale'
    """)
