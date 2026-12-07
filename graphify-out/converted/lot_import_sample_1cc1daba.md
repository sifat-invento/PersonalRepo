<!-- converted from lot_import_sample.xlsx -->

## Sheet: Lots
| Lot | Qty |
| --- | --- |
| ZT-2611-001 | 10 |
| ZT-2611-002 | 10 |
| ZT-2611-003 | 5 |
| ZT-2611-004 | 5 |
## Sheet: Instructions
| Only the FIRST sheet (Lots) is imported. This sheet is just help. |
| --- |
| Column A = Lot number, Column B = Qty (in the unit of the transfer line). |
| A row with a blank Qty is skipped. |
| Receipt: a lot that does not exist yet is created when the receipt is validated. |
| Delivery: the lot must already exist and be free at the source location. |
| The total Qty cannot go over the line demand; extra rows are rejected. |