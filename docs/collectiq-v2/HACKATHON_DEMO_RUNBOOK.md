# CollectIQ — 5-Minute Hackathon Demonstration Runbook

**Synthetic Demo Organization:** `Sahyadri Precision Components` (Pune, Maharashtra — INR, `Asia/Kolkata`)
**Flagship Scenario:** `Apex Auto Components` — `₹1,50,000` invoice overdue 18 days + unanalyzed Hinglish message (`"Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me."`)

## Pre-Demo Checklist (2 min before presenting)
1. Confirm `ENABLE_HACKATHON_DEMO=true` and your presenter email is in `HACKATHON_DEMO_ALLOWED_EMAILS` on Render.
2. Confirm `GET /health` returns `status: ok` (PostgreSQL & Redis healthy).
3. Sign in at `https://collect-iq-six.vercel.app/login` with your authorized presenter email.
4. Click **Load Demo Workspace** (or switch to **Sahyadri Precision Components** if already loaded).
5. Verify the **"Demo workspace · Sample data"** banner is visible.

## 5-Minute Sequence
1. **0:00 — Home (`/`):** Show the 4 KPI cards (`₹18,50,000` outstanding, `₹7,80,000` overdue, weekly estimate, `₹3,20,000` available cash), Today's priorities, and the contextual cash shortage alert.
2. **1:00 — Payment Risk (`/predictiq`):** Show that already-overdue bills display actual days overdue (`18 days overdue`), open issues, and active promises — while upcoming bills show calibrated delay risk ranges.
3. **1:45 — Live Multilingual Customer Message (`/agentiq`):** Open the unanalyzed **Apex Auto Components** thread → click **Analyse message**. Highlight:
   - Explicit **`₹50,000`** payment promise (zero hallucinated remainder!).
   - **`quantity_mismatch`** dispute detected.
   - Invoice-specific reminder pause queued for **human approval** under **Needs approval**.
4. **2:45 — Cash Flow & Goal-Based Collection Planner (`/cashiq?tab=planner`):** Open the linked **Upcoming Staff Payroll** goal (`₹5,00,000` — zero double-counting!). Click **Compare strategies** (`Balanced` vs `Faster collection` vs `Fewer customer contacts` vs `Protect relationships`), select an eligible follow-up, and approve (schedules a `CollectionTask` without touching ledger balances).
5. **4:00 — Bank Reconciliation & What-If (`/reconciliation` & `/cashiq?tab=twin`):** Show matching a synthetic receipt from `datasets/demo/Bank_Statement_Demo.csv` and adjusting a delay in **What-if analysis** without altering real invoices.
6. **4:45 — Safety & Controls (`/settings` → Connected apps):** Highlight honest diagnostic statuses (`disabled_in_demo` for Razorpay, mandatory human approvals, zero real customer messages).
