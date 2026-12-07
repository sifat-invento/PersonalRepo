def migrate(cr, version):
    """Delivery status 'failed' is renamed 'not_delivered'."""
    cr.execute("UPDATE stock_picking SET isl_delivery_status = 'not_delivered' WHERE isl_delivery_status = 'failed'")
