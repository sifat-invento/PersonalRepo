-- Runs when a copy of this database is made for staging (odoo-bin neutralize).
-- A staging copy must never push into the production target database.
UPDATE ir_config_parameter SET value = 'False' WHERE key = 'isl_invoice_sync.enabled';
DELETE FROM ir_config_parameter WHERE key IN (
    'isl_invoice_sync.target_url', 'isl_invoice_sync.target_db', 'isl_invoice_sync.target_key',
    'isl_invoice_sync.target_key_expires');
UPDATE res_users SET active = FALSE WHERE login = 'invoice_sync_export';
-- A staging copy must not mail the production alert address, nor keep the shared signing secret.
DELETE FROM ir_config_parameter WHERE key IN ('isl_invoice_sync.alert_email', 'isl_invoice_sync.hmac_secret');
DELETE FROM res_users_apikeys WHERE user_id IN (SELECT id FROM res_users WHERE login = 'invoice_sync_export');
