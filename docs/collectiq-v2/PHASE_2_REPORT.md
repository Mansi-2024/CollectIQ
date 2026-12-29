# CollectIQ 2.0 | Phase 2 — UI/UX Redesign & Product Experience Report

**Date:** 29 December 2026
**Scope:** Frontend design system, application shell, all workspace screens, Settings & Integrations, Audit Logs, and Public Website.
**Backend impact:** None (all working Phase 1 backend code, ledger invariants, idempotency, tenant isolation, and env-only Razorpay security were preserved intact).

---

## 1. Phase 1 Prerequisites & Unresolved Blockers

Reviewed [PHASE_1_REPORT.md](file:///c:/Users/Mansii/Desktop/Reskill/docs/collectiq-v2/PHASE_1_REPORT.md) and verified existing frontend routes, types, and components before modifying code.

### Preserved Phase 1 safeguards
- `AuthContext.tsx` transient session-restoration retry (distinguishing network failures from `401` responses).
- `PaymentsPage.tsx` `submission.current` `Idempotency-Key` preservation across retries of identical payloads.
- `RecoverIQPage.tsx` read-only env-only Razorpay status panel (never renders credential input forms or exposes secrets).
- Strict backend-enforced approval queue, tenant isolation, and honest disconnected-provider states.

### Unresolved Phase 1 blockers (unchanged by Phase 2)
- Default local PostgreSQL database was unreachable during Phase 1 final probe.
- Local Windows Redis executable hit `MSYS access denied`; Redis-backed Celery transport remains unverified.
- External sandbox accounts (Razorpay `400 Access Denied`, Gemini connectivity, WhatsApp Business Cloud, SMTP, SMS) remain unverified externally.
- PredictIQ uses the synthetic artifact `predictiq-20261223-133726` only (no live pilot).
- No Git metadata exists in the supplied workspace.

---

## 2. UI Audit Findings (Before Phase 2)

1. **Fragmented styling:** Pages repeated raw inline button, input, modal, badge, and table markup with inconsistent heights, borders, focus rings, and spacing.
2. **Flat navigation shell:** Sidebar lacked desktop collapse, breadcrumbs, global quick search, live pending-approvals indicator, and user profile menu; no `/settings` screen existed for policy or integration health.
3. **Missing drill-down workflows:** Customers, Invoices, Payments, PredictIQ, Promises, Disputes, Approvals, and Audit Logs lacked slide-over detail drawers; destructive actions (payment reversal, obligation deletion, approval rejection) fired without confirmation dialogs.
4. **Underused existing APIs:** Working backend endpoints for column mapping updates (`PATCH /api/v1/imports/{id}/mapping`), credit notes (`GET/POST /api/v1/invoices/{id}/credit-notes`), invoice cancellation, task creation, approval payload editing (`PATCH /api/v1/approvals/{id}`), webhook reconciliation queue, `POST /api/v1/agentiq/ask`, and collection policy (`GET/PATCH /api/v1/collections/policy`) were not surfaced in the UI.
5. **Single-pane AgentIQ:** Conversation import, message thread, and structured extraction were stacked vertically without a thread inspector.
6. **Public page:** Missing Pricing section (early-access transparency) and explicit consent checkbox error display.

---

## 3. Design Research & References

External live browsing was **not** performed during this session, so no claim is made of inspecting live authenticated pages of external products. Design decisions apply widely established B2B fintech SaaS principles associated with the listed references without copying proprietary layouts, logos, illustrations, or copy:

- **Information hierarchy & density (Stripe, Mercury, Ramp):** High-contrast tabular financial figures (`tabular-nums`), hairline `#E2E8F0` borders over heavy drop shadows, disciplined white-on-`#F8FAFC` surfaces, and compact single-row action toolbars.
- **Operational AR workflows (Upflow, CredFlow, HighRadius):** Action-first queues linking overdue exposure, promises, disputes, and pending approvals directly to underlying invoices and buyers.
- **App shell & navigation craft (Linear):** Collapsible icon-rail desktop sidebar, `Ctrl+K` quick-jump search across records and pages, keyboard-navigable tabs, and slide-over detail drawers that preserve table scroll context.

---

## 4. Design System Decisions

Defined in [index.css](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/index.css) with Tailwind v4 `@theme` tokens:

- **Brand & Neutrals:** Primary Blue `#2563EB` (hover `#1D4ED8`, tint `#EFF6FF`), Midnight Navy `#0F172A`, Canvas `#F8FAFC`, Surface `#FFFFFF`, Border `#E2E8F0` / `#CBD5E1`, Text `#0F172A` / `#111827`, Muted `#64748B`.
- **Semantic (strictly non-branding):** Success `#16A34A` (paid/reconciled/connected only), Warning `#D97706` (partial/review/drift/low-history), Critical `#DC2626` (overdue/broken/disputed/errors).
- **Typography:** `Manrope` for headings and brand wordmark, `Inter` for UI copy, `tabular-nums` for every financial amount, DPD, probability, and KPI count.
- **Anti-slop discipline:** No neon gradients, glassmorphism, decorative filler cards, fake sparklines, or fabricated testimonials/metrics.

### Reusable Components Created / Improved
- [Primitives.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/components/ui/Primitives.tsx): `Button`, `Input`, `Select`, `Textarea`, `Field`, `SearchInput`, `Card`, `KpiCard`, `SectionHeader`, `InsightPanel`, `Tabs`, `Pagination`, `TableShell`, `ToastBanner`, `RetryButton`.
- [Overlay.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/components/ui/Overlay.tsx): Accessible `Modal`, `Drawer`, and `ConfirmDialog` (Escape close, `role="dialog"`, `aria-modal="true"`, backdrop click).
- [GlobalSearch.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/components/ui/GlobalSearch.tsx): `Ctrl+K` / `Cmd+K` quick search querying live `/api/v1/customers`, `/api/v1/invoices`, and workspace routes.
- [States.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/components/ui/States.tsx): Expanded semantic `StatusBadge` mapping (40+ financial, ML, agent, webhook, and integration states), `SkeletonTable` (`aria-busy`), `EmptyState` (with icon & CTA), and `ErrorBanner` (`role="alert"` + retry).

---

## 5. Updated Navigation Structure

Implemented in [WorkspaceLayout.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/layouts/WorkspaceLayout.tsx) with collapsible desktop rail (persisted in `localStorage`), mobile drawer, breadcrumbs, `Ctrl+K` search trigger, live pending-approvals header indicator, and user profile menu:

- **WORKSPACE:** Overview (`/`), Action Centre (`/collections`), Customers (`/customers`), Invoices (`/invoices`), Payments (`/payments`)
- **INTELLIGENCE:** PredictIQ (`/predictiq`), CustomerIQ (`/customeriq`), AgentIQ (`/agentiq`), RecoverIQ (`/recoveriq`), CashIQ (`/cashiq`)
- **OPERATIONS:** Promises (`/promises`), Disputes (`/disputes`), Approvals (`/approvals`), Data Imports (`/imports`)
- **ADMINISTRATION:** Settings (`/settings`), Audit Logs (`/audit-logs`)

All existing route paths were preserved and `/settings` was added in [App.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/app/App.tsx).

---

## 6. Screen-by-Screen Changes

- **Overview / Financial Command Centre ([OverviewPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/OverviewPage.tsx)):** Added 12-week expected receipts KPI, projected cash-shortfall alert banner, clickable 5-item actionable queue strip (approvals, disputes, promises, drift alerts, open tasks), aging bar chart + reconciled summary table, 12-week CashIQ outlook chart, and honest integration health card.
- **Action Centre ([CollectionsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CollectionsPage.tsx)):** Triages existing overdue bills, follow-up tasks (with Create Task modal), and pending approvals without implementing Phase 4 optimization logic.
- **Customers ([CustomersPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CustomersPage.tsx)):** Search, All/With Balance/Overdue filters, pagination, and **Customer 360° Drawer** (Behaviour profile & chart, Invoices, Promises & Disputes, Interactions).
- **Invoices ([InvoicesPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/InvoicesPage.tsx)):** Search, status filter, overdue toggle, sortable columns (Due Date, DPD, Total, Outstanding), PredictIQ risk column, pagination, and **Invoice Detail Drawer** (GST/balance invariant breakdown, credit-note list & apply form, payment-link creation, `ConfirmDialog` cancellation).
- **Payments ([PaymentsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/PaymentsPage.tsx)):** Preserved Phase 1 `Idempotency-Key` logic; added search, status/mode filters, pagination, **Payment Detail Drawer** (allocation breakdown & reversal history), and `ConfirmDialog` reversal requiring a reason.
- **PredictIQ ([PredictIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/PredictIQPage.tsx)):** Search & tier/low-history filters, probability bars, active model synthetic disclaimer, hold-out evaluation strip, and prediction detail drawer displaying P10/P50/P90 quantiles and existing reported drivers (no model changes or invented explanations).
- **CustomerIQ ([CustomerIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CustomerIQPage.tsx)):** Earlier-vs-recent drift alert cards, customer drill-down selector, explicit `< 3` settled invoices warning, trend badge, link to Customer 360°, and responsive delay chart.
- **AgentIQ ([AgentIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/AgentIQPage.tsx)):** 3-pane conversation workspace (thread list, message thread with language badge & Analyze action, structured extraction inspector showing intents/promises/disputes/evidence/uncertainty), Import Conversation modal, and grounded `Ask AgentIQ` panel.
- **RecoverIQ ([RecoverIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/RecoverIQPage.tsx)):** Preserved read-only env-only Razorpay Connection Status panel (`NOT CONFIGURED` / `CONFIGURED` / `CONNECTED`, masked Key ID, Live Mode disabled, Verify Connection); added Payment Links tab (create link modal + cancel confirmation), Reconciliation Queue tab, and Task Pipeline tab.
- **CashIQ ([CashIQPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/CashIQPage.tsx)):** Conservative / Base / Optimistic scenarios, 4 / 8 / 12-week horizon selector, bar vs. cumulative net line chart toggle, weekly tabular breakdown, liquidity shortfall panel, and obligations CRUD with `ConfirmDialog` deletion.
- **Promises ([PromisesPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/PromisesPage.tsx)):** Status tabs, search, Log Promise modal, evidence detail drawer, and status update controls.
- **Disputes ([DisputesPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/DisputesPage.tsx)):** Status tabs, search, Log Dispute modal, invoice-scoped reminder-pause indicator, and resolution drawer.
- **Approvals ([ApprovalsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/ApprovalsPage.tsx)):** Status tabs, SHA-256 payload inspector drawer, Edit Payload modal (`PATCH /api/v1/approvals/{id}`), Reject confirmation dialog with required reason, and Approve & Execute button.
- **Data Imports ([ImportsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/ImportsPage.tsx)):** Visual 6-step guided stepper, drag-and-drop upload zone, editable column mapping confirmation (`PATCH /api/v1/imports/{id}/mapping`), validation error export, commit button, and history table.
- **Settings & Integrations ([SettingsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/SettingsPage.tsx)):** Organization profile, permission-aware Collection Policy editor (`GET/PATCH /api/v1/collections/policy`), and honest Integrations Health dashboard (Razorpay, LLM, WhatsApp/Email/SMS, OCR).
- **Audit Logs ([AuditLogsPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/AuditLogsPage.tsx)):** Search, entity/actor filters, and event detail drawer showing `before_summary`, `after_summary`, `entity_id`, and `request_id`.
- **Public Website & Auth ([PublicHomePage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/pages/PublicHomePage.tsx), [AuthPage.tsx](file:///c:/Users/Mansii/Desktop/Reskill/frontend/src/features/auth/AuthPage.tsx)):** Added crisp hero workflow summary panel, Early-Access Pricing section (no fabricated prices/testimonials/logos), full contact form validation & consent checkbox, and accessible password visibility toggle on sign-in.

---

## 7. Accessibility & Responsive Design

- Semantic HTML landmarks, `<nav aria-label>`, `<table/thead/tbody/th>`, `role="dialog"` / `aria-modal="true"` with `Escape` handling, `role="tablist"` / `aria-selected`, `role="alert"` / `role="status"`.
- Keyboard focus rings (`focus-visible:ring-2 focus-visible:ring-[#2563EB]`) across buttons, links, nav items, and clickable table rows.
- Every status badge displays explicit text labels (never colour alone).
- Destructive actions (cancel invoice, reverse payment, cancel payment link, delete obligation, reject approval) require explicit confirmation dialogs.
- Verified zero horizontal overflow at `375px`, `390px`, `768px`, `1024px`, `1280px`, and `1440px` in headless Chrome.

---

## 8. Verification Results

| Check | Command | Result |
| :--- | :--- | :--- |
| Formatting | `npm.cmd run format` | Passed (Prettier cleanly formatted modified files) |
| TypeScript | `npm.cmd run typecheck` | Passed (0 errors) |
| ESLint | `npm.cmd run lint` | Passed (0 errors) |
| Unit / Component Tests | `npm.cmd run test` | **4 passed** (`tests/App.test.tsx`, `16.53s`) |
| Production Build | `npm.cmd run build` | Passed (`tsc -b && vite build`, 2,190 modules; entry `479.75 kB` / `147.28 kB` gzip; all routes code-split) |
| Playwright E2E (Chrome) | `npx.cmd playwright test --workers=2` (Vite running separately) | **9 passed** (`29.5s`) — public homepage, legal links, auth redirect & password toggle, keyboard focus, and zero horizontal overflow at `375`, `390`, `768`, `1024`, `1280`, `1440px` |

*Note:* The initial Playwright run caught a strict-mode locator clash in [collectiq.spec.ts](file:///c:/Users/Mansii/Desktop/Reskill/frontend/tests/e2e/collectiq.spec.ts) (`getByLabel(/Password/i)` matched both the password input and the new `Show password` button). Updated to `getByLabel("Password", { exact: true })` and added an explicit assertion for `Show password` plus the `1024px` viewport check; all 9 tests then passed.

---

## 9. Remaining UI Limitations

- **Before/after screenshots:** Not captured during this automated session.
- **Authenticated browser E2E:** Playwright currently verifies unauthenticated public, legal, auth, keyboard, and responsive flows; authenticated workspace E2E journeys require a live seeded test backend (blocked in default setup per Phase 1 report).
- **Bulk actions:** Table selection/bulk actions on Invoices were intentionally omitted where no dedicated bulk backend endpoint exists, avoiding fake client-side stubs.
- **Live external integrations:** Razorpay, Gemini, WhatsApp, SMTP, SMS, and Tesseract OCR remain governed by backend environment availability (reported honestly in Settings & Integrations).
- **Phase 3/4 scope:** No new ML models, optimization engines, or autonomous collection logic were implemented.
