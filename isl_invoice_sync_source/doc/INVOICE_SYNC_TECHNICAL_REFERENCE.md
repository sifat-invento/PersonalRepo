# Invoice Sync — Technical Reference

For developers and support.

[User & Admin Guide](INVOICE_SYNC_USER_GUIDE.md) · [Technical Reference](INVOICE_SYNC_TECHNICAL_REFERENCE.md)

---

## Overview

| Side | Module | Repository | Version |
|---|---|---|---|
| Source: **BIB New System** | `isl_invoice_sync_source` | `bibdev/` | 19.0.1.10.0 |
| Target: **BIBAR (BIB AR)** | `bib_invoice_sync_target` | `bestinbrand/` | 19.0.1.8.0 |

```mermaid
flowchart LR
    subgraph SRC["BIB New System (source)"]
        P["Posting writes queue row"] --> Q["Cron: send, 20 per run"]
        R["Cron: renew key, daily"]
        T["Settings: Test connection"]
    end
    subgraph TGT["BIBAR (target)"]
        V["receive: auth, validate"] --> W["Draft or skipped"]
        V --> L["Receipts log"]
        K["rotate_key"]
        G["ping"]
    end
    Q -- "POST receive" --> V
    R -- "POST rotate_key" --> K
    T -- "POST ping" --> G
```

*Components and the three calls between the systems.*

Names on screens follow the roles: "source system" and "target system". The guide uses BIB New System and BIBAR for the two servers. Status: developed, 83 target tests and 94 source tests, plus the master data tests, not yet committed to git.

> **Careful.** **Upgrade order:** install or upgrade the target (BIBAR) before the source. The source sends fields an older target does not know, and JSON-2 refuses unknown fields.

## How it works

### Sending (source)

- Posting a customer invoice (`out_invoice` only; credit notes are not sent) writes one **queue row** in the same database transaction. `UNIQUE(move_id)` means one row per invoice.
- The scheduled action **Invoice Sync: send queued invoices** runs every 5 minutes. It takes at most **Invoices per run** due rows, oldest first.
- Rows are locked with `FOR UPDATE SKIP LOCKED`, so two runs never send the same invoice. Each row is saved before and after its network call.
- Before sending, the invoice must still be posted. Otherwise the row becomes Failed without sending.
- Any unexpected error counts as one failed attempt. A row never stays in Sending.

### Why a queue, not a direct send

- **No ghost invoices:** a direct call during posting could create a draft in BIBAR and then lose the posting in BIB New System.
- **Posting never waits** for BIBAR, and a slow BIBAR cannot block accountants.
- **No lost invoices:** a failed send stays in the queue and is retried.

### What is sent

| Field | Value |
|---|---|
| `requisition_no` | Invoice number. The unique key. |
| `customer_id`, `customer_name`, `customer_email`, `customer_phone` | Commercial partner of the invoice (the company, not a billing contact). `customer_id` is its Legacy Customer Code (`isl_legacy_customer_code`), else its Customer Code (`isl_customer_code`); BIBAR matches it on `res.partner.customer_id`. The export API sends the same value. |
| `total_accepted_amount`, `total_tax` | Untaxed amount and tax amount in the **company currency** (`amount_untaxed_signed`, `amount_tax_signed`). One total, no lines. |
| `currency` | Currency of those amounts (the source company currency). The target refuses a currency other than its own. |
| `invoice_currency`, `invoice_amount_total` | Original invoice currency and total. Shown in the target note when they differ. |
| `invoice_date` | Invoice date (YYYY-MM-DD). |
| `payment_term` | Name of the posted invoice's Payment Terms (`invoice_payment_term_id`); `false` when empty. Final: the target uses it as sent. |
| `partner_group`, `customer_group`, `department` | Names from the commercial partner, or `false` when empty. |
| `sale_order` | Name(s) of the invoiced sale orders (`invoice_line_ids.sale_line_ids.order_id`), sorted, comma-separated; `false` without an order. |
| `customer_po` | `client_order_ref` of those orders, comma-separated; `false` when none. Never the invoice `ref`. |
| `track_bill_submission`, `track_blocked` | Booleans from the customer (copied from its Partner Group in BIB New System). Always sent. |
| `customer_is_company` | Company (true) or person (false). |
| `customer_street`, `customer_street2`, `customer_city`, `customer_zip` | Address of the commercial partner; `false` when empty. |
| `customer_state`, `customer_country` | ISO-style codes (for example `BD-C`, `BD`). `false` when empty. |
| `customer_contacts` | List of the active child contacts: `ref` (source id), `name`, `type`, `function`, `email`, `phone`, `is_company` and the address keys. Empty list when none. |

### Receiving (target)

- `receive`: creates a **draft** invoice; repeating the same `requisition_no` returns `skipped`. Duplicate creation is blocked by a database rule per company.
- Caller context is discarded, except language and company. Amounts must be finite, non-negative numbers.
- Every answer of `receive`, `ping` and `rotate_key` carries `contract_version` (now 1).
- Groups and department are matched by exact name, case-insensitive. Missing ones are created by default; a new `partner.group` gets `mode_of_payment` = the journal named **Cash** and its manual inbound payment method (the existing BIBAR API defaults). No Cash journal: refused (422, "No 'Cash' journal on the target").
- Set `bib_invoice_sync.create_missing_groups` to `False` to refuse unknown names instead (422, "'partner_group' X does not exist on the target").
- Empty values: without a Partner Group a new partner gets the Cash default (Mode of Payment and payment method line). An existing partner keeps its group and department; without a group and without a Mode of Payment it gets the Cash default.
- Track flags (optional booleans): written to the customer on every receipt. Omitted = unchanged. Both true is refused (422). A new partner group takes the flags it is created with.
- Company flag and address (optional): omitted = unchanged. The address is written as one block (all six parts) when any part is sent; an all-empty block changes nothing. Country is looked up by code (default BD when not sent); an unknown country refuses the receipt (422). An unknown state is left empty and noted in the Receipts log.
- Child contacts (optional list, at most 100): matched on the source id, stored in `isl_source_contact_ref` under the customer. Created or updated, never removed. Invalid list = 422. Children have no Customer ID and are not customers.
- Partner: matched on `customer_id` (the BIBAR `customer_id` field). Found: `name`, `email`, `phone`, groups and department are written when they differ and are not empty. Not found: created with country Bangladesh, `customer_rank` 1. The answer carries `partner_action`: `created` or `updated`.
- Invoice: first sale journal of the company; one line with the service product **Invoice Item**, quantity 1, `price_unit` = `total_accepted_amount`; `ref`, `invoice_origin` and `isl_source_ref` = `requisition_no`; `requisition_number` = `sale_order`; `po_number` = `customer_po`; `delivery_trip_status` = `Completed` (the source posts only after the trip is completed); note "Invoice Sync | Invoice Number: …"; partner group, customer group and department copied from the partner. No `invoice_date`: today.
- Payment terms: `payment_term` (optional) is matched by exact name, case-insensitive, among the payment terms of the company or shared ones, and set as `invoice_payment_term_id`. Empty or not sent: the customer's Payment Terms (`property_payment_term_id`, standard Odoo). Unknown name: refused (422, "Payment term 'X' does not exist on the target"); payment terms are never created.
- After creation the draft must reproduce the sent amounts (untaxed within 0.005, tax within 0.01), otherwise refused (422, "Amounts do not match the source").
- Limits: `requisition_no` and `customer_id` 64 characters, `customer_name` 255, `sale_order`, `customer_po` and `payment_term` 255, currencies 3. Missing prerequisites are refused: product Invoice Item, a sale journal, a fiscal country (taxes).
- Answers: `{contract_version, status: created|skipped, target_id, target_name, partner_action}`. Any refusal is HTTP 422 with the message; the source marks the row Failed. 401/403 (key) also Failed; network errors, 429 and 5xx go to Retry.
- Tax: a percent tax at 4 decimals when it reproduces the source tax; otherwise an exact fixed-amount tax, so the totals always match.
- Each receipt is logged at **Invoice Sync ▸ Receipts**. Rejected receipts are logged too, on their own database cursor.
- Posting on arrival only if the parameter `bib_invoice_sync.post_on_receipt` is `True`. It is not set by default, because posting needs a Samoha invoice id that the source does not have.

### Key service (target) and renewal (source)

| Method | Called by | Purpose |
|---|---|---|
| `receive` | Source queue | Send an invoice. |
| `ping` | Test connection; daily renewal | Check address, database and key. Returns the key expiry. |
| `rotate_key` | Daily renewal, Renew key now | Issue a new 90-day key for the calling service user. At most 3 service keys are kept. |

Only the service user itself can rotate its key. Administrators are refused. Renewal starts 15 days before expiry. Accounting managers get an Inbox message from 7 days before expiry, or at once if the key is refused.

### Retry rules

| Result | Row becomes | Retried? |
|---|---|---|
| created or skipped | Done | — |
| network down, timeout, DNS error | Retry | Yes |
| HTTP 5xx or 429 | Retry | Yes |
| HTTP 403 (target refused this sender: address or signature) | Retry | Yes |
| address, database or key not set | Retry | Yes |
| invalid response body | Retry | Yes |
| HTTP 400, 401, 404 or 422 | Failed | No |
| invoice no longer posted | Failed | No |
| attempt 8 (Max attempts) failed | Failed | No |

Waits double: 2, 4, 8 … 128 minutes, capped at 6 hours. Failed rows are picked up only after **Send again**, which resets the counter.

A 403 is a set-up problem on the target (allowed addresses or signing secret), not a bad invoice. The row keeps retrying; once the target is fixed it goes through. If it reached Failed, use **Send again**.

### Scheduled actions (source)

| Name | Runs | Does |
|---|---|---|
| Invoice Sync: send queued invoices | Every 5 minutes | Recovers rows stuck in Sending for 15+ minutes, then sends due rows. |
| Invoice Sync: renew target key | Daily | Renews the key 15 days before expiry; warns managers when that fails. |
| Invoice Sync: purge old export API audit rows | Daily | Deletes export API audit rows older than 90 days. |
| Invoice Sync: alert on refused export API calls | Hourly | Emails the alert address when refused calls in the last hour reach the threshold. |
| Invoice Sync: purge old attempt logs | Daily | Deletes logs older than "Keep sync logs". |

All run as OdooBot. Do not archive them: an archived action stops silently. Use the **Invoice sync** switch instead.

### Settings and system parameters

| Key | Side | Meaning |
|---|---|---|
| `isl_invoice_sync.enabled` | Source | The switch (set from the Settings screen). |
| `isl_invoice_sync.batch_size`, `.max_attempts`, `.log_retention_days` | Source | Invoices per run (20), Max attempts (8), log retention (90). |
| `isl_invoice_sync.target_url`, `.target_db`, `.target_key` | Source | Target address, database and key. Written by the Settings screen. |
| `isl_invoice_sync.target_key_expires` | Source | Key expiry, learned from the target. Emptied when a new key is pasted. |
| `bib_invoice_sync.create_missing_groups` | Target | Optional. Missing or `True` = create unknown groups and departments; `False` = refuse them. |
| `bib_invoice_sync.post_on_receipt` | Target | Optional. Not present by default. `True` = post on arrival (keep off until a Samoha id is available). |

### API guard (both systems)

Every call made with a service key passes a guard before any method runs. It sits after the key check and is not cached.

| Answer | Cause | What the source does |
|---|---|---|
| 200 | Call accepted. | Continues. |
| 401 | Key missing, wrong, revoked or expired. | Fails the row (fix the key, then **Send again**). |
| 403 | The caller's address is not in the allowed list; or the signature is missing, wrong or older than 5 minutes (target, when a signing secret is stored). | Retries. Fix the setting on the target. |
| 422 | The invoice data is not valid. | Fails the row. |
| 429 | More calls with this key in one minute than the limit. | Retries after the normal wait. |

Every decision (allowed or refused, with the address and method) is written to **Invoice Sync ▸ API Audit** (accounting managers). Rows are kept 90 days. The key and the body are never stored.

| Key | Side | Meaning |
|---|---|---|
| `bib_invoice_sync.allowed_ips`, `isl_invoice_sync.allowed_ips` | Target, Source (export) | Comma-separated addresses or ranges, for example `203.0.113.7, 198.51.100.0/24`. Empty = no address check. A bad entry is ignored, never treated as "allow all". |
| `bib_invoice_sync.rate_limit_per_minute`, `isl_invoice_sync.rate_limit_per_minute` | Target, Source (export) | Calls per key per minute. Default 60 on the target; default off (`0`) on the source export. Keep it above the sender's batch size (20). |
| `bib_invoice_sync.hmac_secret`, `isl_invoice_sync.hmac_secret` | Target, Source | Shared signing secret. Use the same value on both. Empty = no signing. |
| `bib_invoice_sync.require_signature` | Target | `True` = refuse unsigned calls. Ignored while no secret is stored. Default off. |
| `bib_invoice_sync.alert_email`, `isl_invoice_sync.alert_email` | Target, Source (export) | Address that receives the hourly alert. Empty = no alert. |
| `bib_invoice_sync.alert_threshold`, `isl_invoice_sync.alert_threshold` | Target, Source (export) | Refused calls per hour that trigger the alert. Default 20. |

Set them in **Settings ▸ Technical ▸ System Parameters** (developer mode).

**Signing.** The source adds `X-Sync-Timestamp` and `X-Sync-Signature` (HMAC-SHA256 of `<timestamp>.<request path>.<exact request body>`, so a signature is valid for one method only) when a secret is stored. The target checks them when it has a secret. Roll out in this order: (1) deploy the target, (2) deploy the source, (3) store the same secret on both and send one test invoice, (4) set `bib_invoice_sync.require_signature` to `True`. Changing the secret: store the new value on the target first with enforcement off, then on the source, then turn enforcement back on.

**Odoo.sh checklist.**
- Leave the allowed list empty until the production source's outgoing address is confirmed with Odoo support. Then fill it in on the target, test with **Test connection**, and only then rely on it. The address is the one Odoo.sh forwards, so behind the proxy this is the real client address.
- Staging and development branches are copies of production. The shipped `neutralize.sql` on both sides deactivates the service users, deletes their keys, and clears the target address and key, the signing secret and the alert address. Check **Sync Queue** on a new staging branch: it must be disabled.
- Never commit keys or secrets to the repository, including Postman environment files (the shipped one has an empty key).
- Rotate the signing secret and the key when an administrator leaves.
- Odoo's JSON-2 error answers contain a technical traceback of the failing call (standard Odoo behaviour, not removable on Odoo.sh). It can include file paths and values from the failing call, and it is sent only to callers holding a valid key. Do not give the key to anyone who is not a sync system.
- Once the allowed list or signature enforcement is on, Postman calls are refused with 403 unless they come from an allowed address and are signed.
- The pull export may be used by an external client that retries on 429. Before switching its limit on, confirm that client handles 429, and size the limit for its page size (up to 200 invoices per call).

## Security

- **API guard:** address allowlist, per-key rate limit (429), optional request signing, and an audit of every call. See *API guard*.
- **Who can call:** only the service users, with the right group. Other users and anonymous calls are refused (401/403).
- **Keys:** 90-day expiry (group setting `api_key_duration`). Sent only in the `Authorization: bearer` header, never in the address. Odoo stores them hashed.
- **Source export key:** the source exposes no generic model access to the export user. Only the `export_posted_invoices` method is open, and it applies its own company and posted-only filter.
- **Input checks:** JSON-2 rejects unknown fields. Strings are length-limited. Numbers must be finite and non-negative. Dates must be ISO dates.
- **Logs:** the attempt log holds request summaries only, no key values and no customer data beyond the invoice number.
- **Staging copies:** the module ships `neutralize.sql`. A staging copy disables the sync, clears the target key and deactivates the service users.
- **HTTPS enforced:** the target address must start with `https://` (plain `http://` only for `localhost`). Settings refuse it, and the sender never sends the key over plain HTTP.
- **Points for the operator:** keep the list of Settings administrators short; give the pull-API export key only to approved systems (it returns customer email and phone).

## Testing with Postman

Two collections are in the `postman/` folder of each module. Import the collection and its environment, then run the folders in order.

| Collection | Environment | Needs |
|---|---|---|
| `invoice_sync_target.postman_collection.json` | `invoice_sync_target_local.postman_environment.json` | Service key of the target |
| `invoice_sync_source_export.postman_collection.json` | `invoice_sync_source_local.postman_environment.json` | Export key (pull API only) |

### Target (receiver)

1. In Postman, use **File ▸ Import** for both files, then choose the environment **Invoice Sync - Target (local)**.
2. Check `base_url` (the BIBAR web address) and `db` (the BIBAR database). Change them for another server.
3. On BIBAR, go to **Invoice Sync ▸ Configuration ▸ Service Key ▸ Generate new key**. Paste the key into `receiver_key` (Current value).
4. Run the folders in order: **Happy path**, **Security**, **Validation**.
5. Afterwards, delete the draft `POSTMAN-TEST-0001` and the customer `POSTMAN-TEST-CUST` on BIBAR.

| Request | Expected |
|---|---|
| Receive invoice (creates draft) | 200, `status` = created, with `target_id` |
| Receive same invoice again | 200, `status` = skipped, same `target_id` |
| No Authorization header / wrong key | 401 ("User not authenticated…" / "Invalid apikey") |
| Negative amount, amount not a number, missing customer_id or requisition_no, bad invoice_date, unknown field | 422 with a plain message, for example "'customer_id' is required." |

> **Careful.** BIBAR keeps only the 3 newest service keys. Generate one key for testing, not many, or the key the source uses may be removed.

### Source export (optional)

Only needed if another system reads the pull API. Set `base_url`, `db` and `sync_key`, then run the folders. Expect 200 with `invoices` and `next_cursor`; 401 without a valid key; 422 for bad `limit`, `since` or `cursor`.

> **Note.** There is no screen for the export key yet. It is created with the script `scripts/create_api_user.py` on the source server.

## Files

| File | Role |
|---|---|
| `isl_invoice_sync_source/models/isl_invoice_sync_queue.py` | Queue, sending, retries, renewal |
| `isl_invoice_sync_source/models/res_config_settings.py` | Settings screen and Test connection |
| `isl_invoice_sync_source/models/isl_invoice_sync_source.py` | Pull API (export) |
| `isl_invoice_sync_source/data/isl_invoice_sync_cron.xml` | Scheduled actions |
| `isl_invoice_sync_source/data/neutralize.sql` | Staging safety |
| `isl_invoice_sync_source/scripts/` | Optional server scripts: export key, old-invoice backfill |
| `bib_invoice_sync_target/models/bib_invoice_sync_receiver.py` | receive, ping, rotate_key |
| `bib_invoice_sync_target/models/bib_invoice_sync_key_wizard.py` | Service Key screen |
| `*/postman/` | Postman collections and environments |
| `*/tests/` | Automated tests (unit, API, regression, smoke) |
