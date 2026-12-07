from odoo import models
from odoo.http import request

from .isl_invoice_sync_source import EXPORT_GROUP


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _auth_method_bearer(cls):
        """Guard every bearer call made by the export service user (allowlist, rate limit, audit).
        Done after the key is checked and outside the API key cache, so it covers every JSON-2 method of that user."""
        super()._auth_method_bearer()
        user = request.env.user
        if user.share and user.has_group(EXPORT_GROUP):
            request.env['isl.invoice.sync.audit']._sync_guard(request.httprequest, user)
