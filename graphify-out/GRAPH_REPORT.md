# Graph Report - bibdev  (2026-10-20)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 945 nodes · 1775 edges · 76 communities (29 shown, 47 thin omitted)
- Extraction: 100% EXTRACTED · 0% INFERRED · 0% AMBIGUOUS
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `cd116a21`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 4
- Community 5
- Community 6
- Community 7
- Community 8
- Community 9
- Community 10
- Community 11
- Community 12
- Community 13
- Community 14
- Community 15
- Community 16
- Community 17
- Community 18
- Community 19
- Community 21
- Community 22
- Community 23
- Community 24
- Community 25
- Community 26
- Community 27
- Community 28
- Community 29
- Community 30
- Community 33
- Community 35
- Community 36
- Community 37
- Community 38
- Community 39
- Community 40
- Community 42
- Community 43
- Community 44
- Community 45
- Community 46
- Community 47
- Community 48
- Community 49
- Community 50
- Community 51
- Community 52
- Community 53
- Community 54
- Community 55
- Community 60
- Community 68

## God Nodes (most connected - your core abstractions)
1. `module isl_bib_sales` - 77 edges
2. `module isl_bib_contacts` - 55 edges
3. `model isl.sales.analysis` - 47 edges
4. `module isl_bib_inventory` - 45 edges
5. `IslSalesAnalysis` - 43 edges
6. `SaleOrder` - 39 edges
7. `StockPicking` - 27 edges
8. `AccountMove` - 27 edges
9. `ResPartner` - 25 edges
10. `IslPurchasePriceHistory` - 23 edges

## Surprising Connections (you probably didn't know these)
- `action Customer Product Codes (isl_bib_sales.isl_action_product_partner_code)` --opens_model--> `model isl.product.partner.code`  [EXTRACTED]
  isl_bib_sales/views/sale_order_views.xml → isl_bib_inventory/models/isl_product_partner_code.py
- `report Consignment Invoice (isl_bib_sales.action_report_isl_consignment_invoice)` --opens_model--> `model sale.order`  [EXTRACTED]
  isl_bib_sales/report/isl_consignment_invoice.xml → isl_bib_sales/models/sale_order.py
- `access access_isl_product_partner_code_sale_manager [rwcu]` --grants--> `model isl.product.partner.code`  [EXTRACTED]
  isl_bib_sales/security/ir.model.access.csv → isl_bib_inventory/models/isl_product_partner_code.py
- `view isl.product.partner.code list (isl_bib_sales.isl_product_partner_code_view_list)` --view_of--> `model isl.product.partner.code`  [EXTRACTED]
  isl_bib_sales/views/sale_order_views.xml → isl_bib_inventory/models/isl_product_partner_code.py
- `view isl.product.partner.code search (isl_bib_sales.isl_product_partner_code_view_search)` --view_of--> `model isl.product.partner.code`  [EXTRACTED]
  isl_bib_sales/views/sale_order_views.xml → isl_bib_inventory/models/isl_product_partner_code.py

## Import Cycles
- None detected.

## Communities (76 total, 47 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.06
Nodes (41): IslBrand, IslBrandGroup, StockLot, StockMoveLine, StockReturnPicking, access access_isl_partner_group_user [r], access access_isl_brand_group_manager [rwcu], access access_isl_brand_group_user [r] (+33 more)

### Community 2 - "Community 2"
Cohesion: 0.08
Nodes (41): AccountMoveLine, PurchaseOrderLine, IslPurchasePriceHistory, PurchaseReport, access access_isl_purchase_price_history_user [r], action Product Purchase Details (isl_bib_purchase.isl_action_product_purchase_details), action SKU Price History (isl_bib_purchase.isl_action_purchase_price_history), field account.move.line.isl_barcode (+33 more)

### Community 5 - "Community 5"
Cohesion: 0.10
Nodes (19): StockPicking, StockPicking, field stock.picking.isl_attachment_ids, field stock.picking.isl_contact_person_id, field stock.picking.isl_contact_phone, field stock.picking.isl_customer_department_id, field stock.picking.isl_delivery_address, field stock.picking.isl_delivery_status (+11 more)

### Community 6 - "Community 6"
Cohesion: 0.12
Nodes (47): IslSalesAnalysis, action Customer - Gross to Net Sales (isl_bib_sales.isl_action_customer_gross_net), action Customer - Net Sales Margin (isl_bib_sales.isl_action_customer_net_margin), action Product - Net Sales Margin (isl_bib_sales.isl_action_product_net_margin), action Product Sales Details (isl_bib_sales.isl_action_product_sales_details), field isl.sales.analysis.categ_id, field isl.sales.analysis.city, field isl.sales.analysis.company_id (+39 more)

### Community 7 - "Community 7"
Cohesion: 0.06
Nodes (11): ErpNextInvoiceController, _err(), _find_by_name(), _find_or_create_by_name(), _partner_group_create_vals(), _resolve_or_create_partner(), _validate(), _verify_token() (+3 more)

### Community 8 - "Community 8"
Cohesion: 0.07
Nodes (12): IslMushokMixin, field isl.mushok.mixin.isl_mushok_issue_datetime, field isl.mushok.mixin.isl_mushok_number, field isl.mushok.mixin.isl_mushok_state, field isl.mushok.mixin.isl_mushok_user_id, field res.users.chatter_position, model isl.mushok.mixin, module web_chatter_position (+4 more)

### Community 9 - "Community 9"
Cohesion: 0.13
Nodes (26): IslProductClassification, ProductTemplate, field isl.product.classification.active, field isl.product.classification.classification_type, field isl.product.classification.isl_is_tester, field isl.product.classification.name, field isl.product.classification.sequence, field product.template.isl_brand_group_id (+18 more)

### Community 10 - "Community 10"
Cohesion: 0.14
Nodes (20): ResPartner, field res.partner.isl_bib_department_ids, field res.partner.isl_company_type_id, field res.partner.isl_consignment_location_id, field res.partner.isl_customer_code, field res.partner.isl_customer_department_id, field res.partner.isl_customer_group_id, field res.partner.isl_legacy_customer_code (+12 more)

### Community 13 - "Community 13"
Cohesion: 0.10
Nodes (28): access access_hr_department_partner_manager [rwcu], access access_isl_bib_department_manager [rwcu], access access_isl_bib_department_user [r], access access_isl_company_type_manager [rwcu], access access_isl_company_type_user [r], access access_isl_partner_group_manager [rwcu], access access_isl_vendor_type_manager [rwcu], access access_isl_vendor_type_user [r] (+20 more)

### Community 14 - "Community 14"
Cohesion: 0.12
Nodes (9): StockPickingBatch, field stock.picking.batch.isl_departure_time, field stock.picking.batch.isl_driver_phone, field stock.picking.batch.isl_trip_picking_ids, field stock.picking.batch.isl_trip_status, field stock.picking.batch.isl_undelivered_picking_ids, field stock.picking.batch.isl_vehicle_info, view stock.picking.batch inherit (isl_bib_sales.stock_picking_batch_form_isl_trip) (+1 more)

### Community 15 - "Community 15"
Cohesion: 0.13
Nodes (9): SaleOrderLine, field sale.order.line.isl_accepted_qty, field sale.order.line.isl_available_qty, field sale.order.line.isl_barcode, field sale.order.line.isl_default_code, field sale.order.line.isl_dispatched_qty, field sale.order.line.isl_mrp_price, field sale.order.line.isl_partner_sku (+1 more)

### Community 17 - "Community 17"
Cohesion: 0.10
Nodes (17): access access_isl_sales_analysis_user [r], report Consignment Invoice (isl_bib_sales.action_report_isl_consignment_invoice), menu Customer - Gross to Net Sales (isl_bib_sales.isl_menu_customer_gross_net), menu Customer - Net Sales Margin (isl_bib_sales.isl_menu_customer_net_margin), menu Product - Net Sales Margin (isl_bib_sales.isl_menu_product_net_margin), menu Product Sales Details (isl_bib_sales.isl_menu_product_sales_details), module isl_bib_sales, qweb isl_bib_sales.report_isl_consignment_invoice (+9 more)

### Community 18 - "Community 18"
Cohesion: 0.15
Nodes (15): report Mushok 6.3 (isl_bib_sales.action_report_isl_mushok_63_consignment), action Consignment Orders (isl_bib_sales.isl_action_consignment_orders), field sale.order.isl_customer_department_id, field sale.order.isl_customer_group_id, field sale.order.isl_order_type, field sale.order.isl_partner_group_id, field sale.order.isl_po_attachment_ids, field sale.order.isl_rejection_note (+7 more)

### Community 19 - "Community 19"
Cohesion: 0.11
Nodes (6): AccountPayment, InheritAccountPayment, ARPayment, ChequeBounceWizard, CustomerDepartment, CustomerGroup

### Community 21 - "Community 21"
Cohesion: 0.10
Nodes (6): AccountMove, report Mushok 6.3 (isl_bib_sales.action_report_isl_mushok_63), field account.move.isl_invoice_status, model account.move, view account.move inherit (isl_bib_sales.view_move_form_isl_mushok), view account.move inherit (isl_bib_sales.view_out_invoice_tree_isl_mushok)

### Community 23 - "Community 23"
Cohesion: 0.18
Nodes (6): ProductProduct, ProductProduct, field product.product.isl_available_qty, field product.product.isl_requisitioned_qty, field product.product.isl_reserved_qty, view product.product inherit (isl_bib_sales.product_product_stock_tree_isl)

### Community 24 - "Community 24"
Cohesion: 0.18
Nodes (4): PurchaseOrder, module sha_po_create_bill_btn, view purchase.order inherit (isl_bib_purchase.purchase_order_form_isl), view purchase.order inherit (sha_po_create_bill_btn.purchase_order_form_inherit_create_bill_btn)

### Community 25 - "Community 25"
Cohesion: 0.32
Nodes (8): SaleReport, field sale.report.isl_brand_group_id, field sale.report.isl_brand_id, field sale.report.isl_customer_department_id, field sale.report.isl_customer_group_id, field sale.report.isl_order_type, field sale.report.isl_partner_group_id, view sale.report inherit (isl_bib_sales.view_order_product_search_isl)

### Community 26 - "Community 26"
Cohesion: 0.18
Nodes (5): compile(), compileForm(), moveChatter(), onClickChangePosition(), setup()

### Community 27 - "Community 27"
Cohesion: 0.38
Nodes (9): IslProductPartnerCode, access access_isl_product_partner_code_sale_manager [rwcu], field isl.product.partner.code.code, field isl.product.partner.code.name, field isl.product.partner.code.partner_id, field isl.product.partner.code.product_tmpl_id, model isl.product.partner.code, view isl.product.partner.code list (isl_bib_sales.isl_product_partner_code_view_list) (+1 more)

### Community 28 - "Community 28"
Cohesion: 0.31
Nodes (8): IslSaleRejectWizard, access access_isl_sale_reject_wizard_user [rwc], field isl.sale.reject.wizard.note, field isl.sale.reject.wizard.order_id, group Margin Approver (isl_bib_sales.group_isl_margin_approver), group Sales Operations (isl_bib_sales.group_isl_sales_operations), model isl.sale.reject.wizard, view isl.sale.reject.wizard form (isl_bib_sales.isl_sale_reject_wizard_form)

### Community 30 - "Community 30"
Cohesion: 0.43
Nodes (5): ResPartnerBank, field res.partner.bank.clearing_number, field res.partner.bank.isl_branch_name, view res.partner.bank inherit (isl_bib_contacts.view_partner_bank_form_isl), view res.partner.bank inherit (isl_bib_contacts.view_partner_bank_tree_isl)

### Community 33 - "Community 33"
Cohesion: 0.38
Nodes (4): IslVendorMasterMixin, field isl.vendor.master.mixin.active, field isl.vendor.master.mixin.name, model isl.vendor.master.mixin

### Community 35 - "Community 35"
Cohesion: 0.25
Nodes (5): IslBibDepartment, IslCompanyType, IslCustomerDepartment, IslCustomerGroup, IslVendorType

### Community 36 - "Community 36"
Cohesion: 0.29
Nodes (7): access access_isl_customer_group_manager [rwcu], access access_isl_customer_group_user [r], action Customer Groups (isl_bib_contacts.isl_customer_group_action), menu Customer Groups (isl_bib_contacts.isl_customer_group_menu), model isl.customer.group, view isl.customer.group list (isl_bib_contacts.isl_customer_group_view_list), view isl.customer.group search (isl_bib_contacts.isl_customer_group_view_search)

### Community 37 - "Community 37"
Cohesion: 0.60
Nodes (4): HrDepartment, field hr.department.isl_margin_review, field hr.department.isl_requisition_review, view hr.department inherit (isl_bib_sales.view_department_form_isl_sales_flow)

### Community 38 - "Community 38"
Cohesion: 0.33
Nodes (3): action Trips (isl_bib_sales.isl_action_trips), group Logistics Approver (isl_bib_sales.group_isl_logistics_approver), menu Trips (isl_bib_sales.isl_menu_fleet_trips)

### Community 42 - "Community 42"
Cohesion: 0.18
Nodes (14): IslPartnerGroup, field isl.partner.group.bin, field isl.partner.group.city, field isl.partner.group.code, field isl.partner.group.country_id, field isl.partner.group.sale_tax_id, field isl.partner.group.state_id, field isl.partner.group.street (+6 more)

### Community 43 - "Community 43"
Cohesion: 0.40
Nodes (4): record ir.sequence (isl_bib_contacts.seq_isl_customer_code), record ir.sequence (isl_bib_contacts.seq_isl_vendor_code), record ir.sequence (isl_bib_sales.seq_isl_consignment_order), record ir.sequence (isl_bib_sales.seq_isl_mushok_63)

## Knowledge Gaps
- **6 isolated node(s):** `qweb isl_bib_sales.report_isl_consignment_invoice_document`, `qweb isl_bib_sales.report_isl_consignment_invoice`, `qweb isl_bib_sales.report_isl_mushok_63_copy`, `qweb isl_bib_sales.report_isl_mushok_63_document`, `qweb isl_bib_sales.report_isl_mushok_63` (+1 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 289 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **47 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `module isl_bib_sales` connect `Community 17` to `Community 0`, `Community 5`, `Community 6`, `Community 8`, `Community 13`, `Community 14`, `Community 15`, `Community 18`, `Community 21`, `Community 22`, `Community 23`, `Community 25`, `Community 27`, `Community 28`, `Community 29`, `Community 37`, `Community 38`, `Community 43`, `Community 53`, `Community 60`?**
  _High betweenness centrality (0.389) - this node is a cross-community bridge._
- **What connects `qweb isl_bib_sales.report_isl_consignment_invoice_document`, `qweb isl_bib_sales.report_isl_consignment_invoice`, `qweb isl_bib_sales.report_isl_mushok_63_copy` to the rest of the system?**
  _6 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Community 0` be split into smaller, more focused modules?**
  _Cohesion score 0.0597567424643046 - nodes in this community are weakly interconnected._
- **Why does `module isl_bib_contacts` connect `Community 13` to `Community 0`, `Community 33`, `Community 2`, `Community 35`, `Community 36`, `Community 10`, `Community 42`, `Community 43`, `Community 17`, `Community 30`?**
  _High betweenness centrality (0.186) - this node is a cross-community bridge._
- **Should `Community 1` be split into smaller, more focused modules?**
  _Cohesion score 0.125 - nodes in this community are weakly interconnected._
- **Why does `module isl_bib_inventory` connect `Community 0` to `Community 2`, `Community 5`, `Community 9`, `Community 17`, `Community 23`, `Community 27`, `Community 29`?**
  _High betweenness centrality (0.181) - this node is a cross-community bridge._
- **Should `Community 2` be split into smaller, more focused modules?**
  _Cohesion score 0.07946127946127945 - nodes in this community are weakly interconnected._