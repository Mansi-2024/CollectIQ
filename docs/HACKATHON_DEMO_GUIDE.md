# CollectIQ — Hackathon Demo Guide

> All demo records created by `scripts/seed_demo.py` are **100% synthetic DEMO DATA** isolated inside `CollectIQ Demo Manufacturing Co (SYNTHETIC)`.

## 1. Setup & Reset Demo State (Windows PowerShell)

```powershell
# Start PostgreSQL 17 & Redis 8
powershell -ExecutionPolicy Bypass -File scripts/dev-services.ps1 start

# Seed or cleanly reset ONLY the demo organization (blocked when APP_ENV=production)
$env:DEMO_EMAIL = "demo@collectiq.example.in"
$env:DEMO_PASSWORD = "YourLocalDemoPassword!2026"
backend\.venv\Scripts\python.exe scripts/seed_demo.py --reset

# Start backend (Terminal 1)
Set-Location backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Start frontend (Terminal 2)
Set-Location frontend
npm.cmd run dev
```

## 2. Recommended Walkthrough Journey (5 Minutes)

1. **Public Website (`/`):** Introduce the blue-first product vision, 5 engines, dark-navy 6-step flow, and Early Access form.
2. **Sign In (`/login`):** Enter the demo email/password set above (no auth bypass exists).
3. **Overview (`/`):** Show live INR totals, aging distribution chart, and reconciled balance badge.
4. **Invoices & Customers:** Show overdue GST bill (`DEMO-BS-OPEN-101`), partial payment (`DEMO-NP-OPEN-201`), and cold-start buyer (`Konkan Coatings Co`).
5. **PredictIQ (`/predictiq`):** Show calibrated XGBoost + Random Forest risk scores, `P10–P90` delay range, cold-start badge, and chronological synthetic evaluation metrics.
6. **CustomerIQ (`/customeriq`):** Show the deteriorating drift alert for `Bharat Steel Traders [DEMO]` (`~0d` → `+24d`).
7. **CashIQ (`/cashiq`):** Toggle `Conservative / Expected / Optimistic`, show liquidity gap warning and `Zero double-counting verified`.
8. **AgentIQ (`/agentiq`):** Show the stored Hinglish conversation (*"Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me."*) and honest AI provider connection status.
9. **Promises & Disputes:** Show the confirmed partial conditional promise and the invoice-scoped `quantity_mismatch` dispute pausing reminders.
10. **Approval Centre (`/approvals`):** Review and approve the pending polite reminder draft, showing full backend auditability.
11. **RecoverIQ (`/recoveriq`):** Show honest disconnected merchant state and test-mode-by-default isolation model.
