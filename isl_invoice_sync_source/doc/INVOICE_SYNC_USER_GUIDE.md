# Invoice Sync — User & Admin Guide

Posted invoices in BIB New System reach BIBAR automatically.

[User & Admin Guide](INVOICE_SYNC_USER_GUIDE.md) · [Technical Reference](INVOICE_SYNC_TECHNICAL_REFERENCE.md)

---

## How it works

- **Automatic** — A posted invoice reaches BIBAR within 5 minutes.
- **Safe** — If BIBAR is down, the invoice waits and is retried. Nothing is lost.
- **Daily work** — Usually none. Look at the Sync Queue only when a row is **Failed**.

```mermaid
flowchart LR
    A["Accountant posts invoice"] --> B["Sync Queue: Pending"]
    B --> C["Sent every 5 min (20 per run)"]
    C --> D["Draft on BIBAR"]
    C -- "temporary problem" --> E["Retry, automatic"]
    C -- "refused" --> F["Failed: fix, then Send again"]
```

*How an invoice travels, and what happens when it fails.*

1. The accountant posts a customer invoice in **BIB New System**, as usual.
2. Within 5 minutes it arrives in **BIBAR** as a **draft**, with the same date, customer and amounts.
3. The BIBAR accountant completes the draft and posts it.

Only posted customer invoices are sent. Credit notes, bills and journal entries are not.

## One-time set-up

Do this once for each pair of servers. About 15 minutes.

### On BIBAR

1. Install **BIB Invoice Sync (Target)**.
2. Check the prerequisites: the service product **Invoice Item**, a sales journal, a journal named **Cash**, and the fiscal country.
3. Go to **Invoice Sync ▸ Configuration ▸ Service Key ▸ Generate new key**. Copy the key. It is shown only once.

### On BIB New System

1. Install **ISL Invoice Sync (Source)**.
2. Go to **Invoice Sync ▸ Settings**. Fill in **Target address** (the BIBAR web address, starting with `https://`), **Target database** and **Target key** (paste the key from step 3). Click **Save**, then **Test connection**.
3. When the test says "Connected to the target system…", tick **Invoice sync** and click **Save**. The switch is off after installing.

> **Note.** Each customer is matched on BIBAR by its **Legacy Customer Code** against the BIBAR **Customer ID**. A customer without a Legacy Customer Code is sent with its **Customer Code** instead. Invoices of customers with neither are refused. The BIB New System server must be able to reach the BIBAR address.

### Before go-live

- Take a full backup of both databases.
- **Install or upgrade BIBAR first**, then BIB New System. An older BIBAR refuses the newer messages.
- **Set the flags before the first sync.** On each Partner Group in BIB New System, set **Track Bill Submission** and **Track Blocked** as needed. BIB New System's values are copied to BIBAR with each invoice, so a group left unset switches the flags off on BIBAR for its customers. Never set both on one group.
- **Set the flags before the first sync.** On each Partner Group in BIB New System, set **Track Bill Submission** and **Track Blocked** as needed. BIB New System's values are copied to BIBAR with each invoice, so a group left unset switches the flags off on BIBAR for its customers. Never set both on one group.
- **Decide about old invoices.** Invoices posted before go-live are not sent automatically. Sending them creates one draft on BIBAR for each, so do it only after approval.

## Daily use

The **Sync Queue** shows one row per invoice. Open it at **Invoice Sync ▸ Sync Queue**. It opens on **Not Done**, so finished rows are hidden.

| State | What it means | What to do |
|---|---|---|
| **Pending** | Waiting for the next send (within 5 minutes). | Nothing |
| **Sending** | Being sent now. | Nothing |
| **Retry** | BIBAR could not be reached. It is tried again by itself. | Nothing |
| **Done** | BIBAR has the draft. | Nothing |
| **Failed** | BIBAR refused it, or all tries are used up. | Read **Last error**, fix the cause (see [Troubleshooting](#trouble)), then **Send again** |

### Send again

Tick the Failed rows, open **⚙ Actions**, and choose **Send again**. Only accounting managers can do this.

### Dates

BIBAR keeps the invoice date from BIB New System. The time it arrived is not used for accounting.

### Currency

Amounts always arrive in the company currency (BDT). An invoice in another currency is converted at the rate on the invoice, and the BIBAR note shows the original, for example "Original: USD 1150.00".

> **Careful.** If an invoice is changed in BIB New System **after** it is Done, BIBAR is not updated. Correct the BIBAR draft by hand. An invoice reset to draft before it was sent is not sent; its row becomes Failed.

## What BIBAR does with each invoice

Every invoice that arrives becomes one **draft** customer invoice on BIBAR. Nothing is posted automatically.

### The draft invoice

| On the BIBAR draft | Value |
|---|---|
| Customer | Found or created by **Legacy Customer Code** (else **Customer Code**) against the BIBAR **Customer ID** (see below). |
| Invoice date | The same date as in BIB New System. If it is empty, the day it arrives. |
| Reference, Source document | The BIB New System invoice number, for example INV/26-27/0014. |
| Requisition Number | The **Sale Order** number, for example S00062. An invoice of several orders lists them all, separated by commas. Empty when the invoice has no sale order. |
| PO Number | The **Customer PO Reference** of the sale order, for example PO-DEMO-5-12. Empty when the order has none. |
| Payment Terms | The **Payment Terms** of the posted BIB New System invoice, for example 30 Days. They are final: BIBAR uses them as they are. If the invoice has none, the customer's Payment Terms in BIBAR are used. If BIBAR has no payment terms with that name, the invoice is refused and its row becomes **Failed**: create them in BIBAR, then **Send again**. |
| Delivery Trip Status | **Completed**, always. BIB New System posts an invoice only after its delivery trip is completed. |
| Journal | The first sales journal of the company. |
| Invoice line | One line: product **Invoice Item**, quantity 1, price = untaxed amount. The individual BIB New System lines are not copied. |
| Tax | A sales tax with the same rate, for example 15%. It is found or created automatically. If one rate cannot give the exact tax (mixed rates), a fixed tax such as "Exact tax 1800.00" is used, so the totals always match. |
| Partner Group, Customer Group, Department | Taken from the customer. |
| Track Bill Submission, Track Blocked | Taken from the customer's Partner Group in BIB New System. They make the invoice follow BIBAR's bill submission or block workflow. |
| Track Bill Submission, Track Blocked | Taken from the customer's Partner Group in BIB New System. They make the invoice follow BIBAR's bill submission or block workflow. |
| Note | "Invoice Sync \| Invoice Number: … \| Amount: … \| Tax: …", plus "Original: USD …" for an invoice in another currency. |
| Status | **Draft.** The BIBAR accountant adds the Samoha invoice id and posts it. |

Before saving, BIBAR checks that its untaxed amount and tax equal the amounts sent. If not, the invoice is refused, so a wrong total never reaches BIBAR.

### The customer

| Case | What happens on BIBAR |
|---|---|
| The code exists as a Customer ID | That customer is used. Its name, email and phone are updated to the BIB New System values when they differ. Groups and department are updated when they are filled in. |
| The code is new | A new customer is created with the name, email, phone, groups and department, country Bangladesh. |
| The invoice is addressed to a contact person | The parent company is used: its code, name and groups. |
| No Legacy Customer Code and no Customer Code | The invoice is refused and its row becomes **Failed**. |
| Company or person | Taken from the customer in BIB New System. |
| Address | Street, street 2, city, ZIP, state and country are copied as one block. An empty address in BIB New System keeps the BIBAR address. A state that is not on BIBAR is left empty and noted in the Receipts log. |
| Contacts | The customer's contacts (people, invoice and delivery addresses) are created on BIBAR under the customer. A contact is matched by its BIB New System record, so a rename updates it. A contact deleted in BIB New System stays on BIBAR. |

> **Note.** BIB New System is the master for customer name, email and phone. A change made only on BIBAR is overwritten by the next invoice of that customer. An empty value in BIB New System never erases a BIBAR value.

### Customer groups and department

Each invoice carries the customer's **Partner Group**, **Customer Group** and **Department** from BIB New System. BIBAR looks them up by name (upper or lower case does not matter).

| On BIBAR | What happens |
|---|---|
| The name exists | It is used as is. |
| The name does not exist (default) | It is created automatically. A new Partner Group gets Mode of Payment **Cash**, the same as the existing BIBAR API. |
| The name does not exist and automatic creation is off | The invoice is refused and its row becomes **Failed**. |
| Empty in BIB New System | New customer: no group, and Mode of Payment **Cash** is set. Existing customer: keeps its BIBAR group. If it has no group and no Mode of Payment, Cash is set. |

> **Note.** To turn automatic creation off, on BIBAR switch on developer mode, open **Settings ▸ Technical ▸ System Parameters** and add `bib_invoice_sync.create_missing_groups` with value `False`. Delete the parameter to turn creation back on.

### The same invoice sent twice

BIBAR never creates a second draft for the same invoice number. A repeat is answered "skipped" and the row shows **Done**, so **Send again** is always safe.

### Receipts log on BIBAR

**Invoice Sync ▸ Receipts** on BIBAR lists every arrival with its result: **Created**, **Skipped** or **Error** with the reason. Refused invoices are listed too.

## When sending fails

- **Temporary problem** (BIBAR down or busy): the row goes to **Retry** and is tried again automatically. The wait doubles each time: 2, 4, 8 … 128 minutes.
- **Refused** (wrong data, wrong or expired key, invoice no longer posted): the row goes to **Failed** at once. Fix the cause, then **Send again**.
- After 8 tries (the default **Max attempts**) a Retry row becomes **Failed**. That is about 4½ hours.
- Every try is recorded in **Invoice Sync ▸ Sync Log** and on the row itself (kept 90 days).

## Key renewal (automatic)

The key renews itself 15 days before it expires. You do not need to do anything.

- If renewal fails, the accounting managers get an **Inbox** message from 7 days before expiry.
- To check the date at any time, look at **Key expires** in Settings.

### If you get the Inbox message

1. On BIBAR, go to **Invoice Sync ▸ Configuration ▸ Service Key ▸ Generate new key** and copy the key.
2. On BIB New System, paste it into **Target key**, click **Save**, then **Test connection**.
3. Click **Send again** on the Failed rows.

> **Note.** Renew at once with **Renew key now** in Settings. If you suspect the key was leaked, click **Revoke all keys** on BIBAR (**Invoice Sync ▸ Configuration ▸ Service Key ▸ Revoke all keys**), then generate a new one.

## Settings

Go to **Invoice Sync ▸ Settings**.

| Setting | Default | What it does |
|---|---|---|
| **Invoice sync** | Off | The on/off switch for sending. |
| **Invoices per run** | 20 | How many invoices each 5-minute run sends. 100 queued invoices take about 25 minutes. |
| **Max attempts** | 8 | Tries before a row becomes Failed. |
| **Keep sync logs (days)** | 90 | How long attempt logs are kept. |

Administrators also see the **Target connection** block with the address, database, key, key expiry, and the buttons **Test connection** and **Renew key now**.

## Emergency stop

Untick **Invoice sync** and click **Save**. Sending stops at once. Invoices keep queuing, and they go out when you tick it again. Nothing is lost.

> **Careful.** Do not archive or delete the scheduled actions to pause the sync. Use the switch.

## Troubleshooting

| What you see | What to do |
|---|---|
| Target is not configured | Fill in **Target connection** on BIB New System, click **Save**, then **Test connection**. |
| Target unreachable | Wait. It is retried automatically. |
| Target rejected (401) | Generate a new key (**Invoice Sync ▸ Configuration ▸ Service Key ▸ Generate new key**), paste it in **Target key**, then **Send again**. |
| Target refused this sender (403) | The target does not accept this server's address or signature yet. Ask the administrator of the target to check the allowed addresses and signing secret. The row keeps retrying and goes through once fixed; if it reached Failed, click **Send again**. |
| Target busy (429) | The target is limiting calls. Wait; it is retried automatically. |
| 'customer_id' is required | Give the customer a **Legacy Customer Code**, then **Send again**. |
| Invoice is no longer posted | If it was posted again, **Send again**. If it was cancelled, nothing to do. |
| Row stuck in Sending | It returns to Retry by itself after 15 minutes. |
| The target address must start with https:// | Enter the BIBAR address with `https://`. Plain `http://` works only for `localhost`. |
| Amounts are in … but this company books in … | The two systems use different company currencies. Contact your developer. |
| 'partner_group' … does not exist on the target | Create the group on BIBAR (or switch automatic creation back on), then **Send again**. The same applies to customer_group and department. |
| No 'Cash' journal on the target | A new Partner Group needs a journal named **Cash** on BIBAR. Create it (**Accounting ▸ Configuration ▸ Journals**, type Cash), then **Send again**. |
| Product 'Invoice Item' (service) does not exist on the target | On BIBAR create a service product named **Invoice Item**, then **Send again**. |
| No sales journal for company … | On BIBAR create a sales journal (**Accounting ▸ Configuration ▸ Journals**), then **Send again**. |
| The company has no fiscal country | On BIBAR set the fiscal country in **Accounting ▸ Configuration ▸ Settings**, then **Send again**. |
| Amounts do not match the source for … | BIBAR could not reproduce the totals. Send the **Last error** text to your developer. |
| '…' cannot be negative | The invoice has a negative total. Correct it in BIB New System (credit notes are not sent). |
| '…' is longer than … characters | Shorten the value in BIB New System (invoice number and customer code 64, customer name 255), then **Send again**. |
| Only failed rows can be sent again | Tick only **Failed** rows before choosing **Send again**. |
| A customer cannot track bill submission and blocked at the same time. | Set only one of **Track Bill Submission** and **Track Blocked** on the Partner Group in BIB New System, then **Send again**. |
| 'customer_country' … does not exist on the target. | The country code of the customer in BIB New System has no match on BIBAR. Correct the country on the customer in BIB New System, then **Send again**. |
| State shows empty on BIBAR, Receipts log says "not found on the target" | Add the state under its country on BIBAR, then correct the address in BIB New System and **Send again**. The invoice itself was created. |
| 'customer_contacts' … | A contact in the list is invalid (missing ref or name, too many contacts, repeated ref). Send the **Last error** text to your developer. |
| Test connection: 404 "ping does not exist" | The BIBAR module is older than this guide. Upgrade it on BIBAR. |

Anything else: send the **Last error** text and the row number to your developer.
