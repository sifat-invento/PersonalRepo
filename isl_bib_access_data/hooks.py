import json
import logging
from pathlib import Path

_logger = logging.getLogger(__name__)
DATA = json.loads((Path(__file__).parent / 'data' / 'roles_users.json').read_text())


def post_init_hook(env):
    """Load BIB users, access profiles and approval rules (idempotent). Runs as the Administrator."""
    env = env(user=env.ref('base.user_admin'), su=False)
    ref = lambda x: env.ref(x).id
    # ---------------- users ----------------
    Users = env['res.users'].with_context(no_reset_password=True, mail_create_nolog=True, mail_notrack=True)
    umap = {}
    for u in DATA['users']:
        login = u['email'].strip().lower()
        rec = Users.search([('login', '=', login)])
        if not rec:
            rec = Users.create({'name': u['name'], 'login': login, 'email': u['email'], 'password': '123',
                                'phone': ' '.join(u['phone'].split()) or False, 'group_ids': [(4, ref('base.group_user'))]})
        umap[(u['name'])] = rec
    _logger.info('BIB users: %s', len(umap))

    # ---------------- app levels per role (same as the approved prototype) ----------------
    LV = {
     'R1': {'Contacts': 'readonly', 'Sales': 'user', 'Inventory': 'readonly', 'Dashboards': 'readonly'},
     'R2': {'Contacts': 'readonly', 'Sales': 'full', 'Inventory': 'readonly', 'Dashboards': 'readonly'},
     'R3': {'Contacts': 'full', 'Sales': 'user', 'Inventory': 'full', 'Purchase': 'full', 'Invoicing': 'user', 'Fleet': 'readonly', 'Dashboards': 'readonly'},
     'R4': {'Contacts': 'readonly', 'Sales': 'user', 'Inventory': 'user', 'Purchase': 'readonly', 'Invoicing': 'user'},
     'R5': {'Sales': 'readonly', 'Inventory': 'user', 'Invoicing': 'readonly', 'Fleet': 'user'},
     'R6': {'Sales': 'readonly', 'Inventory': 'user', 'Purchase': 'readonly', 'Fleet': 'readonly'},
     'R7': {'Inventory': 'user', 'Fleet': 'user'},
     'R8': {'Contacts': 'readonly', 'Inventory': 'readonly', 'Purchase': 'readonly', 'Invoicing': 'full'},
     'R9': {'Contacts': 'readonly', 'Sales': 'readonly', 'Inventory': 'readonly', 'Purchase': 'readonly', 'Invoicing': 'full', 'Fleet': 'readonly', 'Dashboards': 'readonly'},
     'R10': {'Contacts': 'full', 'Sales': 'readonly', 'Inventory': 'readonly', 'Purchase': 'readonly', 'Dashboards': 'full'},
     'R11': {'Contacts': 'readonly', 'Sales': 'readonly', 'Inventory': 'readonly', 'Purchase': 'readonly', 'Invoicing': 'readonly', 'Fleet': 'readonly', 'Dashboards': 'readonly'},
    }
    OWN = {'R1': ['Sales'], 'R7': ['Inventory']}
    APPS = ['Contacts', 'Sales', 'Inventory', 'Purchase', 'Invoicing', 'Fleet', 'Dashboards']
    EXTRA = {'R3': ['isl_bib_sales.group_isl_margin_approver', 'isl_bib_sales.group_isl_logistics_approver'],
             'R4': ['isl_bib_sales.group_isl_sales_operations'], 'R7': ['isl_bib_sales.group_isl_logistics_approver']}
    def groups_for(code):
        lv, g = LV[code], []
        for app, l in lv.items():
            if app == 'Sales': g.append('sales_team.group_sale_manager' if l == 'full' else 'sales_team.group_sale_salesman' if app in OWN.get(code, []) else 'sales_team.group_sale_salesman_all_leads')
            elif app == 'Inventory': g.append('stock.group_stock_manager' if l == 'full' else 'stock.group_stock_user')
            elif app == 'Purchase': g.append('purchase.group_purchase_manager' if l == 'full' else 'purchase.group_purchase_user')
            elif app == 'Invoicing': g.append({'full': 'account.group_account_manager' if code == 'R9' else 'account.group_account_user', 'user': 'account.group_account_invoice', 'readonly': 'account.group_account_readonly'}[l])
            elif app == 'Fleet': g.append('fleet.fleet_group_manager' if l == 'full' else 'fleet.fleet_group_user')
            elif app == 'Contacts' and l == 'full': g.append('base.group_partner_manager')
        return g + EXTRA.get(code, [])

    Menu = env['ir.ui.menu'].with_context(lang='en_US')
    roots = {m.name: m for m in Menu.search([('parent_id', '=', False)])}
    Profile = env['om.access.profile']
    for r in DATA['roles']:
        code, name = r['code'], r['name']
        p = Profile.search([('name', '=', name)])
        note = '\n'.join(k + ': ' + ', '.join(v) for k, v in r['sec'].items() if v)
        vals = {'name': name, 'note': note, 'strictness': 'additive',
                'user_ids': [(6, 0, [umap[u['name']].id for u in DATA['users'] if u['code'] == code])],
                'granted_group_ids': [(6, 0, [ref(x) for x in groups_for(code)])]}
        if code == 'R11': vals['global_readonly'] = True
        if p: p.write(vals)
        else: p = Profile.create(vals)
        for app in APPS:
            menu = roots.get(app)
            if not menu: _logger.warning('no app menu %s', app); continue
            level = LV[code].get(app, 'none')
            p._om_set_level(menu, '', {'level': level})
            if app in OWN.get(code, []):
                p._om_set_menu_rights(menu, '', {'records': 'own'})
        _logger.info('BIB profile %s: %s users', name, len(p.user_ids))

    # ---------------- approval rules (only gaps; trip / requisition / margin approvals already exist as groups) ----------------
    USER_OF = {c: [umap[u['name']].id for u in DATA['users'] if u['code'] == c] for c in LV}
    LNAME = {r['code']: r['name'] for r in DATA['roles']}
    RULES = [
     # name, model, trigger, label, method, domain, [roles]
     ('Purchase Order approval', 'purchase.order', 'button', 'Confirm Order', 'button_confirm', '[]', ['R3', 'R9']),
     ('Stock Adjustment approval', 'stock.quant', 'button', 'Apply', 'action_apply_inventory', '[]', ['R3', 'R9']),
     ('Write-off approval', 'stock.scrap', 'button', 'Validate', 'action_validate', '[]', ['R3', 'R9']),
     ('Issue Invoice', 'account.move', 'button', 'Confirm', 'action_post', "[('move_type', '=', 'out_invoice')]", ['R4']),
     ('Vendor Bill posting', 'account.move', 'button', 'Confirm', 'action_post', "[('move_type', '=', 'in_invoice')]", ['R8', 'R9']),
     ('Credit Note posting', 'account.move', 'button', 'Confirm', 'action_post', "[('move_type', 'in', ('out_refund', 'in_refund'))]", ['R8', 'R9']),
     ('Issue Mushok', 'account.move', 'button', 'Generate Mushok', 'action_isl_generate_mushok', '[]', ['R4']),
     ('Payment approval', 'account.payment', 'button', 'Confirm', 'action_post', '[]', ['R9']),
     ('Stock Transfer approval and validate', 'stock.picking', 'button', 'Validate', 'button_validate', "[('picking_type_code', '=', 'internal')]", ['R3', 'R6']),
     ('Goods Receipt validate', 'stock.picking', 'button', 'Validate', 'button_validate', "[('picking_type_code', '=', 'incoming')]", ['R6']),
     ('Close Trip', 'stock.picking.batch', 'button', 'Done', 'action_done', '[]', ['R6']),
     ('Pricelist approval', 'product.pricelist', 'create', False, False, '[]', ['R9']),
     ('Vendor Bank Account approval', 'res.partner.bank', 'create', False, False, '[]', ['R9']),
    ]
    ORDER = ['R7', 'R6', 'R4', 'R3', 'R8', 'R9']
    Rule = env['dynamic.approval.rule']
    for i, (name, model, trig, label, method, dom, roles) in enumerate(RULES, 1):
        if Rule.search([('name', '=', name)]): _logger.info('rule exists %s', name); continue
        roles = sorted(roles, key=ORDER.index)
        Rule.create({'name': name, 'sequence': i * 10, 'model_id': env['ir.model']._get(model).id, 'trigger': trig,
                     'button_label': label, 'method_name': method, 'domain': dom,
                     'level_ids': [(0, 0, {'sequence': k * 10, 'name': LNAME[c], 'user_ids': [(6, 0, USER_OF[c])], 'group_ids': [(6, 0, [] if USER_OF[c] else [ref('account.group_account_user')])]}) for k, c in enumerate(roles, 1)]})
        _logger.info('BIB rule %s', name)
