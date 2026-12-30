# CollectIQ — Goal-Based Collection Planner Validation Report (Phase C)

## Defects Found & Fixed During Phase C Independent Audit
1. **Incremental vs Baseline Allocation (`planner/service.py`):** Previously `remaining_funding_gap` subtracted `total_requested` instead of non-baseline `total_potentially_accelerated`, allowing baseline-expected invoices to mask an uncovered gap. Fixed so only incremental (`requested - baseline_expected_before_deadline`) reduces `remaining_needed` and `remaining_funding_gap`.
2. **Cross-Goal Reserved Cash (`planner/service.py`):** `_sum_other_goals_reserved_cash()` now subtracts `reserved_cash` held by other active goals when calculating `eligible_opening_cash` for a second competing goal.
3. **Cross-Goal Payment Credit Cap (`receivables/service.py`):** `record_payment()` and `reverse_payment()` now consume/deduct `rem_credit` / `rem_rev` sequentially across active `CollectionGoalAllocation` rows so a single `₹40,000` payment can never credit more than `₹40,000` total across multiple goals.

## Scenario Validation Matrix (A–L)

| Scenario | Description | Verified Outcome |
| --- | --- | --- |
| **A** | `₹5L` goal − `₹2L` cash − `₹80k` expected | `additional_cash_required = "220000.00"` |
| **B** | Linked existing `₹5L` / `₹9L` payroll obligation | `other_obligations_through_deadline = "0.00"` (zero double-counting) |
| **C** | 4-strategy comparison (`balanced`, `faster_collection`, `fewer_customer_contacts`, `protect_relationships`) | Distinct ordering & cap logic verified; API returns all 4 strategies |
| **D** | Invoice already expected before deadline | Excluded from incremental gap reduction (`accel_available <= 0`) |
| **E** | `₹5.5L` gap, `₹2L` eligible invoices | Reports `total_potentially_accelerated = "200000.00"`, `remaining_funding_gap = "350000.00"` |
| **F** | Missed promise / excluded buyer replan | Version increments `v1 -> v2`, `CollectionPlanRevision` saved, excluded buyer dropped |
| **G** | Dispute opened after plan generation | Stale approval returns item in `invalidated_item_ids`, `created_tasks = 0` |
| **H** | Partial settlement (`₹40,000 / ₹80,000`) | `verified_received` updates accurately; remaining balance updated |
| **I** | Two competing active goals (cash & invoice) | Goal 2 sees `other_goals_reserved_cash = "50000.00"`; total credited capped at `₹40,000.00` |
| **J** | Promise alone vs verified funds | Promise yields `on_track`, **never** `achieved`; verified funds yield `achieved` |
| **K** | Cancel goal | Status = `cancelled`; allocations set to `released`; payment history untouched |
| **L** | Payment reversal | `verified_received` decrements atomically back to `₹0.00` |

*Note on automatic vs explicit replanning:* When payments or reversals occur, `verified_received_amount` updates automatically inside the same DB transaction. Generating a new plan version (`v+1`) is an **explicit user-triggered review-and-replan action** (no silent automatic task replacement).
