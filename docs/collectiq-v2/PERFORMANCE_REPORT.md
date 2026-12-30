# CollectIQ — Performance Measurement Report (Phase C)

**Environment:** Local Windows x86_64, Python 3.12.16, PostgreSQL 17.12, Redis local, Vite production build (`dist/`). Measured on an isolated synthetic **Sahyadri Precision Components** workspace (50 customers, 500 invoices, 496 payments, 496 allocations, 40 open invoices, 16 overdue invoices, 15 obligations, 40 risk predictions).

## Backend Latency & Memory (n = 5 runs per endpoint)

| Operation | Median | p95 | Notes |
| --- | ---: | ---: | --- |
| Full 500-invoice demo provision + 50 profiles + 40 ML scores + forecast + payroll goal | **`7,730.9 ms`** | — | Single run (`tracemalloc` peak **`14.9 MB`**) |
| Receivables overview (`get_receivables_overview`) | **`3.6 ms`** | **`4.6 ms`** | SQL aggregation |
| 12-week Cash Flow forecast (`compute_cashflow_forecast`) | **`14.4 ms`** | **`15.3 ms`** | Daily + weekly Decimal math |
| 4-strategy Collection Planner comparison (`compare_strategies_for_goal`) | **`42.3 ms`** | **`122.1 ms`** | Bulk-loaded, zero N+1 queries |
| Cold ML model artifact load (clean snapshot `backend/` cwd) | **`8,226.1 ms`** | — | Includes cold sklearn/xgboost/pandas import; `8.33 MB` bundle |

## Frontend Production Bundle Chunks (`vite build`)

| Chunk | Size (Raw) | Notes |
| --- | ---: | --- |
| `index-*.js` | **`474.2 KB`** | Core SPA shell (gzip ~`148.9 KB`) |
| `BarChart-*.js` | **`387.4 KB`** | Lazy-loaded Recharts chunk (gzip ~`109.0 KB`) |
| `CashIQPage-*.js` | **`61.4 KB`** | Includes Forecast, Collection Planner, Shortfall & What-If tabs |
| `WorkspaceLayout-*.js` | **`35.8 KB`** | Navigation shell & workspace switcher |
| `SettingsPage-*.js` | **`24.2 KB`** | Profile, policy, portal, 11-component diagnostics |
| `InvoicesPage-*.js` | **`17.4 KB`** | Invoices table & filters |
| `PredictIQPage-*.js` | **`16.3 KB`** | Payment risk & overdue view |

## Notes & Scope Limitations
- 1,000 / 5,000 / 10,000-invoice synthetic load benchmarks were **not** executed during this pass; 500-invoice workspace represents the target MSME hackathon demonstration scale (`< 45 ms` median on all interactive queries).
- No uncontrolled load testing was run against public production servers.
