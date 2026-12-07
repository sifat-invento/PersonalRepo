from datetime import datetime, timezone

from odoo import api, models
from odoo.exceptions import AccessError, UserError

EXPORT_GROUP = 'isl_invoice_sync_source.group_invoice_sync_api'
CONTRACT_VERSION = 1
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
UTC_SECONDS = '%Y-%m-%dT%H:%M:%SZ'
UTC_MICROSECONDS = '%Y-%m-%dT%H:%M:%S.%fZ'


class IslInvoiceSyncSource(models.AbstractModel):
    """Read-only export of posted customer invoices for the invoice sync.

    Called over JSON-2 (POST /json/2/isl.invoice.sync.source/export_posted_invoices) by the portal
    service user. The user has no generic model access: the method checks the group, then reads with sudo
    and its own fixed scope (posted customer invoices of the companies in context).
    The client never supplies a domain: only the time window, the page cursor and the page size.
    """
    _name = 'isl.invoice.sync.source'
    _description = 'Invoice Sync Export (source)'

    @api.model
    def export_posted_invoices(self, since=None, cursor=None, limit=DEFAULT_LIMIT):
        # Explicit gate: an abstract model has no access row of its own, so the method checks the group itself
        if not (self.env.user.has_group(EXPORT_GROUP) or self.env.user.has_group('base.group_system')):
            raise AccessError(self.env._("This user is not allowed to use the invoice sync export."))
        page_size = self._sync_page_size(limit)
        # The method reads with sudo (no generic model access is granted to the service user), so the
        # scope the rules used to give is applied here: customer invoices of the companies in context
        domain = [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                  ('company_id', 'in', self.env.companies.ids)]
        if since:
            domain.append(('write_date', '>=', self._sync_parse_time(since, 'since')))
        if cursor:
            cursor_time, cursor_id = self._sync_parse_cursor(cursor)
            domain += ['|', ('write_date', '>', cursor_time),
                       '&', ('write_date', '=', cursor_time), ('id', '>', cursor_id)]

        moves = self.env['account.move'].sudo().search(
            domain, order='write_date asc, id asc', limit=page_size + 1)
        has_more = len(moves) > page_size
        moves = moves[:page_size]

        if moves:
            next_cursor = self._sync_format_cursor(moves[-1])
        else:
            next_cursor = cursor or None
        return {
            'contract_version': CONTRACT_VERSION,
            'invoices': [self._sync_invoice_payload(move) for move in moves],
            'next_cursor': next_cursor,
            'has_more': has_more,
        }

    # ---- payload -------------------------------------------------------------------------------

    def _sync_invoice_payload(self, move):
        # Same customer master data as the push path: the commercial partner, not a billing contact
        partner = move.partner_id.commercial_partner_id
        return {
            'source_ref': move.name,
            'invoice_date': move.invoice_date.isoformat() if move.invoice_date else False,
            'currency': move.currency_id.name,
            'amount_untaxed': move.amount_untaxed,
            'amount_tax': move.amount_tax,
            'amount_total': move.amount_total,
            'updated_at': move.write_date.strftime(UTC_SECONDS),
            'customer': {
                # Same rule as the push: Legacy Customer Code, else the Customer Code.
                'customer_id': (partner.isl_legacy_customer_code or '').strip() or partner.isl_customer_code or False,
                'name': partner.name or False,
                'email': partner.email or False,
                'phone': partner.phone or False,
                'partner_group': partner.isl_partner_group_id.name or False,
                'customer_group': partner.isl_customer_group_id.name or False,
                'department': partner.isl_customer_department_id.name or False,
            },
        }

    # ---- input handling (strict, every bad value is rejected) -----------------------------------

    @staticmethod
    def _sync_page_size(limit):
        if isinstance(limit, bool) or (isinstance(limit, float) and not limit.is_integer()):
            raise UserError("'limit' must be a whole number.")
        try:
            size = int(limit)
        except (TypeError, ValueError):
            raise UserError("'limit' must be a whole number.") from None
        if size < 1:
            raise UserError("'limit' must be at least 1.")
        return min(size, MAX_LIMIT)

    @staticmethod
    def _sync_parse_time(text, name):
        """ISO 8601 timestamp, UTC. A trailing 'Z' or an explicit offset is converted to naive UTC."""
        try:
            value = datetime.fromisoformat(str(text).replace('Z', '+00:00'))
            if value.tzinfo is not None:
                value = value.astimezone(timezone.utc).replace(tzinfo=None)
        except (ValueError, OverflowError):
            raise UserError(f"'{name}' must be an ISO 8601 timestamp, for example 2026-11-01T00:00:00Z.") from None
        return value

    def _sync_parse_cursor(self, text):
        """Cursor is '<write_date UTC with microseconds>|<move id>', as issued by next_cursor."""
        try:
            stamp, move_id = str(text).split('|')
            return datetime.strptime(stamp, UTC_MICROSECONDS), int(move_id)
        except (ValueError, TypeError):
            raise UserError("'cursor' is not valid. Use the next_cursor value from the previous page.") from None

    @staticmethod
    def _sync_format_cursor(move):
        return f"{move.write_date.strftime(UTC_MICROSECONDS)}|{move.id}"
