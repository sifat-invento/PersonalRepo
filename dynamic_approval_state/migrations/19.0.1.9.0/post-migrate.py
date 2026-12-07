def migrate(cr, version):
    """Amount Field became a path (amount_field_path). Python conditions are converted in
    end-migrate, once the documents' modules (purchase, ...) are loaded."""
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'dynamic_approval_rule' AND column_name = 'amount_field_id'
    """)
    if cr.fetchone():
        cr.execute("""
            UPDATE dynamic_approval_rule r
               SET amount_field_path = f.name
              FROM ir_model_fields f
             WHERE f.id = r.amount_field_id
               AND r.amount_field_path IS NULL
        """)
