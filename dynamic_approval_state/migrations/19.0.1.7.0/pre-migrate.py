def migrate(cr, version):
    """Field tracking rules are removed: tracking is always on. Their Action menu entries
    are not tied to any xmlid, so remove them here."""
    cr.execute("SELECT to_regclass('approval_history_rule')")
    if not cr.fetchone()[0]:
        return
    cr.execute("""
        DELETE FROM ir_act_server
         WHERE id IN (SELECT binding_action_id FROM approval_history_rule
                       WHERE binding_action_id IS NOT NULL)
    """)
    # this extension anchors on rule_id: drop it before the new form is validated against it
    cr.execute("""
        DELETE FROM ir_ui_view WHERE id IN (
            SELECT res_id FROM ir_model_data
             WHERE module = 'dynamic_approval_state' AND model = 'ir.ui.view'
               AND name = 'view_approval_history_form_dyn')
    """)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'dynamic_approval_state' AND model = 'ir.ui.view'
           AND name = 'view_approval_history_form_dyn'
    """)
