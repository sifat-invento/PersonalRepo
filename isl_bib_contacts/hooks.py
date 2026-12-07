# Partner fields, vendor masters and code sequences used to live in isl_bib_purchase and
# isl_bib_sales. Hand their ownership to this module so existing data and sequence
# counters survive when those modules are upgraded.
MOVED_PATTERNS = [
    'field_res_partner__isl_%',
    'field_res_partner_bank__isl_%',
    '%isl_vendor_code_uniq%',
    '%isl_customer_code_uniq%',
    '%isl_company_type%',
    '%isl_vendor_type%',
    '%isl_bib_department%',
    '%isl_vendor_master_mixin%',
    '%isl_partner_bib_department_rel%',
    'seq_isl_vendor_code',
    'seq_isl_customer_code',
]
MOVED_MODELS = ('ir.model', 'ir.model.fields', 'ir.model.constraint', 'ir.model.relation', 'ir.sequence')


def pre_init_hook(env):
    cr = env.cr
    for pattern in MOVED_PATTERNS:
        cr.execute("""
            UPDATE ir_model_data
               SET module = 'isl_bib_contacts'
             WHERE module IN ('isl_bib_purchase', 'isl_bib_sales')
               AND model IN %s
               AND name LIKE %s
        """, (MOVED_MODELS, pattern))


def post_init_hook(env):
    """Give codes to the customers and vendors that exist before installation, oldest first."""
    Partner = env['res.partner'].with_context(active_test=False)
    Partner.search([('parent_id', '=', False), '|', ('customer_rank', '>', 0), ('supplier_rank', '>', 0)], order='id')._isl_assign_codes()
