<!-- converted from lot_import_reject_test.xlsx -->

## Sheet: Lots
| Lot | Qty |
| --- | --- |
| ZT-2611-101 | 10 |
|  | 5 |
| ZT-2611-102 | abc |
| ZT-2611-103 | -2 |
| ZT-2611-101 | 3 |
| ZT-2611-104 |  |
| ZT-2611-105 | 999 |
## Sheet: Instructions
| Only the FIRST sheet (Lots) is imported. This sheet is just help. |
| --- |
| Column A = Lot number, Column B = Qty (in the unit of the transfer line). |
| A row with a blank Qty is skipped. |
| Receipt: a lot that does not exist yet is created when the receipt is validated. |
| Delivery: the lot must already exist and be free at the source location. |
| The total Qty cannot go over the line demand; extra rows are rejected. |
| Test file rows: 101 valid | blank lot | text qty | negative qty | 101 repeated | 104 blank qty = skipped | 105 over demand (or not in stock on a delivery) |