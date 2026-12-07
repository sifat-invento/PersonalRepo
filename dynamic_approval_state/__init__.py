from . import controllers
from . import models
from . import wizard


def uninstall_hook(env):
    """Remove the fields, views and actions added to the approved models."""
    rules = env['dynamic.approval.rule'].with_context(active_test=False).search([])
    env['dynamic.approval.rule']._remove_document_ui(set(rules.mapped('model_name')))
