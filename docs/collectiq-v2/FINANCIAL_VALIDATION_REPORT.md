# CollectIQ — Independent Financial Validation Report (Phase C)

All scenarios verified via pure-`Decimal` arithmetic (`ROUND_HALF_UP` to `0.01`), independent SQL `SUM(...)` cross-checks, and automated regression suites (`test_phase_a_unit.py`, `test_phase_b_planner.py`, `test_phase_c_qa.py`).

| # | Scenario | Expected | Verified Actual | Status |
| --- | --- | --- | --- | --- |
| 1 | Partial settlement (`₹1,50,000 − ₹50,000`) | `₹1,00,000.00` | `₹1,00,000.00` (API + SQL `SUM`) | **PASS** |
| 2 | Full settlement (`₹1,00,000` remaining) | `₹0.00`, `paid` | `₹0.00`, `paid` | **PASS** |
| 3 | Duplicate payment (`Idempotency-Key` header) | Single posting | Single posting, identical payment `id` returned | **PASS** |
| 4 | Reversal of `₹50,000` payment | Outstanding restored to `₹1,50,000.00`, goal progress decremented | `₹1,50,000.00`, `verified_received = ₹0.00` | **PASS** |
| 5 | Payment promise (`₹50,000`) | Outstanding unchanged (`₹1,50,000.00`) | `₹1,50,000.00` | **PASS** |
| 6 | Invoice dispute (quantity mismatch) | Outstanding unchanged; reminders paused for affected bill only | `₹1,50,000.00`; reminders paused | **PASS** |
| 7 | Week 1 / Week 2 positive balance despite negative W2 net | W1 `₹10,36,806.25`, W2 `₹8,41,212.98`, shortage `₹0.00` | Exact match; `shortfall_warnings = []`; `movement_warnings` = 1 info item | **PASS** |
| 8 | Full-horizon reconciliation (`₹3.2L + ₹18.5L − ₹23.11L`) | Net `-₹4,61,000.00`, closing `-₹1,41,000.00` | Exact match | **PASS** |
| 9 | Day 3 negative, Day 7 positive | `first_shortfall_date = 2027-01-03`, deadline `<= 2027-01-03` | Exact match (`peak = ₹1,00,000.00`, `closing = ₹1,00,000.00`) | **PASS** |
| 10 | Missing opening cash (`None`) | `opening_cash_status = "unknown"`, never `0.00` | Exact match | **PASS** |
| 11 | Excess payment allocation (`₹2,00,000 > ₹1,50,000`) | Rejected (`400`/`409`/`422`) | Rejected | **PASS** |
| 12 | Cross-currency allocation (`USD` → `INR`) | Rejected (`400`/`409`/`422`) | Rejected | **PASS** |
| 13 | Concurrent approvals / duplicate task prevention | Single `CollectionTask` created | `created_tasks=1`, second call `skipped_duplicates=1` | **PASS** |
| 14 | Opening cash vs payment reconciliation policy | `available_cash` is point-in-time recorded balance; paid invoices leave future inflows immediately | Verified in `test_forecast_and_rescue_parity_and_no_double_counting` | **PASS** |

## Same-Day Ordering Convention
`cashflow_math.py` applies **`inflows_before_outflows`**: receipts expected on day `d` credit before obligations due on day `d`. This avoids false warnings when morning receipts fund evening disbursements, though it can conceal a same-day morning liquidity dip if an obligation debits earlier than the incoming receipt.
