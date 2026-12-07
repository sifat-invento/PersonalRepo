def migrate(cr, version):
    """Routing Number is now the standard Clearing Number field: carry existing values over."""
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'res_partner_bank' AND column_name = 'isl_routing_number'
    """)
    if not cr.fetchone():
        return
    cr.execute("""
        UPDATE res_partner_bank
           SET clearing_number = isl_routing_number
         WHERE COALESCE(isl_routing_number, '') <> ''
           AND COALESCE(clearing_number, '') = ''
    """)
