{
    'name': 'Dynamic Approval State',
    'version': '19.0.1.9.0',
    'summary': 'Multi-level approvals on any button of any model, configured from the UI, '
               'without changing the standard workflow',
    'description': """
Dynamic Approval State
======================
Put any action button (Confirm Order, Post, Validate...) of any model behind a
multi-level approval, without code and without touching the model's own status
or methods.

* Rule per model / button, with an optional condition (e.g. amount > 50,000) and an
  optional Python condition (ratios between fields, budget check with the Budget app)
* Unlimited approval levels, approvers by user, group and / or the requester's
  manager or department manager
* Delegations: who approves instead of an absent approver, by dates and amounts
* Optional check of the same button when other code runs it
* Master data: new records stay archived until approved, changes of chosen fields are
  kept aside until approved
* Approvers get a to-do activity and approve or reject from the document itself
* Approval status banner and Approve / Reject buttons added to the form automatically
* Only clicks made from the user interface are checked: e-commerce, automations,
  scheduled actions and other modules keep running the standard flow
* Every step (request, approval, rejection, cancellation, final run) is also recorded
  in Approval History

Approval History
----------------
Field tracking is always on. Every change to a stored field of a model with an active
approval rule is stored with the user, date, old and new value. The same applies to the
approval rules and their levels.

* "Approval History" entry added to the Action menu of every model with a rule
* Optional mixin to show the history as a tab on your own forms
""",
    'category': 'Productivity',
    'author': 'Sifat',
    'website': '',
    'license': 'LGPL-3',
    'depends': ['base', 'web', 'mail'],
    'data': [
        'security/approval_history_security.xml',
        'security/dynamic_approval_security.xml',
        'security/ir.model.access.csv',
        'views/approval_history_views.xml',
        'wizard/dynamic_approval_reject_wizard_views.xml',
        'views/dynamic_approval_request_views.xml',
        'views/dynamic_approval_rule_views.xml',
        'views/dynamic_approval_delegation_views.xml',
        'views/dynamic_approval_menus.xml',
        'views/approval_history_dynamic_views.xml',
        'data/dynamic_approval_data.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'dynamic_approval_state/static/src/**/*',
        ],
    },
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': True,
}
