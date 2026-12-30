# CollectIQ — Customer-First UX & Navigation Refinement Report

**Date:** 29 Dec 2026  
**Scope:** Frontend UI, navigation, plain-language copy, Home dashboard, Customer Portal, and regression verification. Zero backend, database schema, ML model, authentication, or credential changes were made.

---

## 1. Previous vs. New Navigation Structure

### Previous Sidebar (4 groups, 18 links)
- **Workspace:** Overview, Action Centre, Customers, Invoices, Payments
- **Intelligence:** PredictIQ, CustomerIQ, AgentIQ, RecoverIQ, CashIQ
- **Operations:** Promises, Disputes, Approvals, MSME Protection, Reconciliation, Data Imports
- **Administration:** Settings, Audit Logs

### New Sidebar (7 primary + 2 bottom links)
**Primary navigation:**
1. **Home** (`/`) — Financial overview, Today's priorities, Cash flow outlook, Quick actions, Recent activity
2. **Invoices** (`/invoices`) — Sub-nav: *All invoices* · *Overdue invoices* (`?overdue=true`) · *Payment risk* (`/predictiq`) · *Import data* (`/imports`)
3. **Customers** (`/customers`) — Sub-nav: *Customer list* · *Payment behaviour* (`/customeriq`)
4. **Follow-ups** (`/collections`) — Sub-nav: *Today's tasks* · *Customer messages* (`/agentiq`) · *Payment promises* (`/promises`) · *Payment issues* (`/disputes`) · *Needs approval* (`/approvals`)
5. **Payments** (`/payments`) — Sub-nav: *Received payments* · *Payment links* (`/recoveriq`) · *Match bank payments* (`/reconciliation`)
6. **Cash Flow** (`/cashiq`) — Tabs: *Forecast & upcoming expenses* · *Manage cash shortfall* · *What-if analysis*
7. **Reports** (`/reports`) — Sub-nav: *Ageing & collections* · *Payment rights* (`/msme-protection`) · *Activity log* (`/audit-logs`)

**Bottom navigation:**
8. **Settings** (`/settings`) — Tabs: *Business profile* · *Setup checklist* · *Reminder rules* · *Safety pause* · *Customer portal* · *Connected apps* · *Plans & usage*
9. **Help** (`/help`) — Quick-start guides and plain-language glossary

All existing deep-link URLs remain intact and render directly with the appropriate parent navigation item highlighted and section sub-navigation displayed.

---

## 2. Complete Terminology Mapping (Customer-Facing Workspace)

| Previous Internal Term | New Customer-Facing Label |
| :--- | :--- |
| PredictIQ | Payment risk |
| CustomerIQ | Payment behaviour |
| AgentIQ | Customer messages |
| RecoverIQ | Payment links |
| CashIQ | Cash flow |
| Smart Data Hub | Import data |
| Action Centre | Today's tasks |
| Promise Tracker / Promises-to-Pay | Payment promises |
| Dispute Centre / Disputes | Payment issues |
| Approval Centre | Needs approval |
| Cash Rescue Simulator / Planner | Manage cash shortfall |
| Digital Twin | What-if analysis |
| Bank Statement Reconciliation | Match bank payments |
| MSME Payment Protection | Payment rights |
| Automation Safety & Emergency Pause | Reminder rules & emergency pause |
| Operating Obligations | Upcoming expenses |
| Behavioural Drift / Drift Alerts | Changes in payment behaviour |
| Organization Profile | Business profile |
| Integration Centre | Connected apps |
| Audit Logs | Activity log |
| Deteriorating | Paying slower |
| Insufficient historical data / Low History | Needs more history |
| Predicted settlement date | Expected payment date |
| Forecast liquidity deficit / Shortfall warning | You may run short of cash |
| Reconciliation completed | Payments matched successfully |
| Manual intervention required | Needs your review |
| Provider disconnected / Not Configured | Connect account |
| Structured Extraction / Entity extraction | Message details |
| Demo Workspace • Synthetic Data | Demo workspace · Sample data |

### External Customer Portal (`PortalPage.tsx`)
- Buyer Portal → **Customer Portal**
- Invoices → **My invoices**
- Confirmed Payments → **Payment history**
- Commit, Dispute or Ask → **Promise a payment / Report an issue**
- Submit Commitment → **Submit Promise**
- Raise Invoice Dispute / Submit Dispute → **Report an issue / Report Issue**

Internal risk scores, private notes, cash forecasts, and internal engine names are not exposed in the customer portal.

---

## 3. Home Dashboard Redesign (5 Owner Questions)

1. **How much money am I owed?** → **Total outstanding** (actual recorded balance) & **Overdue payments** (actual overdue balance).
2. **Who hasn't paid me?** → **Today's priorities** table showing customer, invoice, amount, days late, reason, and direct action button.
3. **Whom should I follow up with today?** → Prioritized top-5 queue with **View all** linking to *Follow-ups → Today's tasks*.
4. **Will I have enough cash for upcoming expenses?** → **Expected this week** (clearly marked *Estimate*), **Available cash** (real recorded value or honest *"Not set"* prompt — never invented), **Cash flow outlook** chart, and contextual *"You may run short of cash"* banner when a genuine shortfall exists.
5. **What should I do next?** → **Quick actions** (*Import invoices*, *Record payment*, *Analyse customer message*, *Create payment link*) plus plain-language **Recent activity**.

---

## 4. Files Created & Modified

**Created:**
- `frontend/src/components/ui/SectionSubNav.tsx`
- `frontend/src/pages/ReportsPage.tsx`
- `frontend/src/pages/HelpPage.tsx`
- `docs/collectiq-v2/CUSTOMER_FIRST_UX_REPORT.md`
- `docs/collectiq-v2/screenshots/before_*.png` & `after_*.png`

**Modified:**
- `frontend/src/app/App.tsx`
- `frontend/src/layouts/WorkspaceLayout.tsx`
- `frontend/src/components/ui/GlobalSearch.tsx`
- `frontend/src/components/ui/States.tsx`
- `frontend/src/features/demo/DemoWorkspaceControls.tsx`
- `frontend/src/pages/OverviewPage.tsx`
- `frontend/src/pages/InvoicesPage.tsx`
- `frontend/src/pages/PredictIQPage.tsx`
- `frontend/src/pages/ImportsPage.tsx`
- `frontend/src/pages/CustomersPage.tsx`
- `frontend/src/pages/CustomerIQPage.tsx`
- `frontend/src/pages/CollectionsPage.tsx`
- `frontend/src/pages/AgentIQPage.tsx`
- `frontend/src/pages/PromisesPage.tsx`
- `frontend/src/pages/DisputesPage.tsx`
- `frontend/src/pages/ApprovalsPage.tsx`
- `frontend/src/pages/PaymentsPage.tsx`
- `frontend/src/pages/RecoverIQPage.tsx`
- `frontend/src/pages/ReconciliationPage.tsx`
- `frontend/src/pages/CashIQPage.tsx`
- `frontend/src/pages/MsmeProtectionPage.tsx`
- `frontend/src/pages/AuditLogsPage.tsx`
- `frontend/src/pages/SettingsPage.tsx`
- `frontend/src/pages/PortalPage.tsx`
- `frontend/tests/App.test.tsx`
- `frontend/tests/DemoWorkspace.test.tsx`
- `frontend/tests/e2e/collectiq.spec.ts`

---

## 5. Before & After Screenshots

Captured with Playwright against mocked Sahyadri Precision Components API responses (`₹18,50,000.00` outstanding, `₹7,80,000.00` overdue, `₹3,20,000.00` available cash, `₹5,00,000.00` salaries):

- Home (Desktop 1440px): `screenshots/before_home_1440.png` → `screenshots/after_home_1440.png`
- Home (Mobile 390px): `screenshots/before_home_390.png` → `screenshots/after_home_390.png`
- Customer Messages (1440px): `screenshots/before_messages_1440.png` → `screenshots/after_messages_1440.png`
- Cash Flow (1440px): `screenshots/before_cashflow_1440.png` → `screenshots/after_cashflow_1440.png`

---

## 6. Accessibility & Visual Findings

- **Fixed:** Sidebar reduced from 18 flat links to 7 clear primary + 2 account destinations with `aria-current="page"`, collapsible rail mode, and mobile drawer.
- **Fixed:** Top search shortcut `<kbd>Ctrl K</kbd>` given `whitespace-nowrap shrink-0` so it no longer wraps onto two lines.
- **Fixed:** Status badges pair concise text labels with semantic colours (never colour alone).
- **Fixed:** Cash Flow horizon `<Select>` width constrained (`w-28`) so header controls stay compact and aligned.
- **Fixed:** Non-invoice alert rows on Home no longer show misleading `"Upcoming"` text under the Overdue column.
- **Verified:** Zero horizontal page overflow at `1440px`, `1280px`, `1024px`, `768px`, `390px`, and `375px` via Playwright.

---

## 7. Verification Results

| Check | Result |
| :--- | :--- |
| TypeScript (`tsc --noEmit`) | **Passed — 0 errors** |
| ESLint (`eslint .`) | **Passed — 0 errors** (5 `react-refresh/only-export-components` warnings in `SectionSubNav.tsx`) |
| Prettier (`prettier --check` on key modified files) | Formatted `OverviewPage.tsx` and `DemoWorkspaceControls.tsx` |
| Vitest (`npm.cmd run test`) | **Passed — 6/6** (`DemoWorkspace.test.tsx`, `App.test.tsx`) |
| Production build (`tsc -b && vite build`) | **Passed** (`13.70s`) |
| Playwright E2E (`--workers=1`) | **Passed — 11/11** (homepage, auth redirect, 6 responsive viewports, keyboard Tab focus, authenticated demo workspace flow + zero internal engine names + Reports/Help + `/predictiq` deep link, and Customer Portal separation) |

---

## 8. Remaining UX Issues / Items Left Intact

- **Public marketing homepage (`PublicHomePage.tsx`):** Preserved as-is because existing public branding copy and homepage assertions intentionally describe CollectIQ's five engines.
- **ESLint `react-refresh` warnings:** `SectionSubNav.tsx` exports both nav item arrays and the component; moving the arrays to a separate `.ts` file removes the 5 warnings if desired later.
- **Internal table/API identifiers:** Routes such as `/predictiq`, `/customeriq`, `/agentiq`, `/recoveriq`, `/cashiq` and API paths remain unchanged to preserve deep links and backend compatibility.
- **Visual polish note:** The `after_cashflow_1440.png` screenshot was captured right before the final `w-28` select width and `"You may run short of cash"` heading tweaks; both are included in the verified production build.
- **Uncommitted changes:** Nothing has been committed, pushed, or deployed per instructions.
