def migrate(cr, version):
    """Same Partner Group name is allowed when the codes differ: drop the unique name constraint.
    Name and code keep their values; the display name "[code] name" is computed, not stored."""
    cr.execute("ALTER TABLE isl_partner_group DROP CONSTRAINT IF EXISTS isl_partner_group_name_uniq")
