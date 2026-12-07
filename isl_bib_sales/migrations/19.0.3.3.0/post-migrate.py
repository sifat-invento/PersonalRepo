def migrate(cr, version):
    """National Sales (old department code NS) keeps its margin review."""
    cr.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'isl_customer_department'")
    if not cr.fetchone():
        return
    cr.execute("""
        UPDATE hr_department h
           SET isl_margin_review = TRUE
          FROM isl_customer_department d
         WHERE upper(d.code) = 'NS' AND h.name->>'en_US' = d.name->>'en_US'
    """)
    cr.execute("DROP TABLE isl_customer_department CASCADE")
