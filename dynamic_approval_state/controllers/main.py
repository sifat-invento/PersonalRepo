from odoo import http
from odoo.http import request

from odoo.addons.web.controllers.dataset import DataSet
from odoo.addons.web.controllers.utils import clean_action

from ..models.dynamic_approval_rule import CODE_CALL_MARKER, UI_RECORD_MARKER

# Web client calls saving a record: checked by the master data rules of the model.
RECORD_SAVE_METHODS = ('web_save', 'create', 'write', 'copy', 'action_unarchive', 'toggle_active')


def _mark_checked(kwargs, model, method, ids):
    """kwargs whose context tells the patched method these ids were checked already."""
    context = dict(kwargs.get('context') or {})
    context[CODE_CALL_MARKER] = (model, method, tuple(ids))
    return dict(kwargs, context=context)


class DynamicApprovalDataSet(DataSet):
    """Approval is checked where the web client calls a button, not inside the model
    method itself: code that calls the same method (e-commerce, automations, crons,
    other modules) keeps the standard behaviour."""

    def _dynamic_approval_ids(self, model, method, args):
        if not args or model not in request.env:
            return None
        if method not in request.env['dynamic.approval.rule']._get_guard_map().get(model, ()):
            return None
        func = getattr(type(request.env[model]), method, None)
        if func is None or getattr(func, '_api_model', False):
            return None
        ids = args[0]
        return [ids] if isinstance(ids, int) else list(ids or [])

    def _mark_record_save(self, model, method, kwargs):
        """kwargs whose context tells the master data rules the save comes from a form."""
        if method not in RECORD_SAVE_METHODS or model not in request.env \
                or not request.env['dynamic.approval.rule']._get_record_rule_map().get(model):
            return kwargs
        context = dict(kwargs.get('context') or {})
        context[UI_RECORD_MARKER] = model
        return dict(kwargs, context=context)

    @http.route()
    def call_button(self, model, method, args, kwargs, path=None):
        kwargs = self._mark_record_save(model, method, kwargs)
        ids = self._dynamic_approval_ids(model, method, args)
        if not ids:
            return super().call_button(model, method, args, kwargs, path=path)

        Rule = request.env['dynamic.approval.rule']
        context = kwargs.get('context') or {}
        allowed_ids, approved_requests, notification = Rule._approval_check(
            model, method, ids, context)
        result = False
        if allowed_ids:
            result = super().call_button(
                model, method, [allowed_ids, *args[1:]],
                _mark_checked(kwargs, model, method, allowed_ids), path=path)
            approved_requests._mark_done()
        if notification:
            return clean_action(notification, env=request.env)
        return result

    @http.route()
    def call_kw(self, model, method, args, kwargs, path=None):
        kwargs = self._mark_record_save(model, method, kwargs)
        ids = self._dynamic_approval_ids(model, method, args)
        if not ids:
            return super().call_kw(model, method, args, kwargs, path=path)

        Rule = request.env['dynamic.approval.rule']
        approved_requests = Rule._approval_check_strict(
            model, method, ids, kwargs.get('context') or {})
        result = super().call_kw(model, method, args,
                                 _mark_checked(kwargs, model, method, ids), path=path)
        approved_requests._mark_done()
        return result
