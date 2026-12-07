from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Simple Python conditions become More Than / Up To / Budget. Runs at the end of the
    upgrade so amount paths into other modules' models (comparative statements) resolve."""
    env = api.Environment(cr, SUPERUSER_ID, {'active_test': False})
    env['dynamic.approval.rule'].search([])._convert_python_conditions()
