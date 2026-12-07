def migrate(cr, version):
    """The models of the removed field tracking rules are gone: drop their tables."""
    cr.execute("DROP TABLE IF EXISTS approval_history_rule_line")
    cr.execute("DROP TABLE IF EXISTS approval_history_rule CASCADE")
