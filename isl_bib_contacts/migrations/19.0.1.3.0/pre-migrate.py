def migrate(cr, version):
    """The Customer / Vendor checkboxes are replaced by Odoo's customer / vendor ranks:
    keep contacts that were ticked by hand recognised as customers / vendors."""
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'isl_is_customer'")
    if not cr.fetchone():
        return
    cr.execute("UPDATE res_partner SET customer_rank = 1 WHERE isl_is_customer AND COALESCE(customer_rank, 0) = 0")
    cr.execute("UPDATE res_partner SET supplier_rank = 1 WHERE isl_is_vendor AND COALESCE(supplier_rank, 0) = 0")
