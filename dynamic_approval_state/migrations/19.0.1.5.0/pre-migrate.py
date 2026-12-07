OLD = 'dynamic_approval_history'
NEW = 'dynamic_approval_state'


def migrate(cr, version):
    """dynamic_approval_history is merged into this module: take over its records."""
    cr.execute("SELECT id FROM ir_module_module WHERE name = %s", (OLD,))
    row = cr.fetchone()
    if not row:
        return
    old_module_id = row[0]

    cr.execute("""
        DELETE FROM ir_model_data old
         USING ir_model_data new
         WHERE old.module = %s AND new.module = %s AND new.name = old.name
    """, (OLD, NEW))
    cr.execute("UPDATE ir_model_data SET module = %s WHERE module = %s", (NEW, OLD))

    for table in ('ir_model_constraint', 'ir_model_relation'):
        cr.execute(f"""
            DELETE FROM {table} old
             USING {table} new
             WHERE old.module = %s AND new.module = %s AND new.name = old.name
        """, (old_module_id, _module_id(cr, NEW)))
        cr.execute(f"UPDATE {table} SET module = %s WHERE module = %s",
                   (_module_id(cr, NEW), old_module_id))

    cr.execute("DELETE FROM ir_module_module_dependency WHERE name = %s", (OLD,))
    cr.execute("DELETE FROM ir_model_data WHERE module = 'base' AND model = 'ir.module.module' "
               "AND name = %s", ('module_' + OLD,))
    cr.execute("DELETE FROM ir_module_module WHERE id = %s", (old_module_id,))


def _module_id(cr, name):
    cr.execute("SELECT id FROM ir_module_module WHERE name = %s", (name,))
    return cr.fetchone()[0]
