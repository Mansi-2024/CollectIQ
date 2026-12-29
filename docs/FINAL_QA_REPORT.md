# CollectIQ — Final QA Report

See [`PROMPT_4_COMPLETION_REPORT.md`](PROMPT_4_COMPLETION_REPORT.md) for full executed command output and pass counts across:
- Backend: `ruff`, `mypy`, `pytest` (unit, real PostgreSQL integration, tenant isolation, ML leakage, cold-start, Hinglish test adapter, approval tamper/duplicate protection, Razorpay webhook signature & reconciliation, liveness & security headers).
- Frontend: `prettier`, `tsc --noEmit`, `eslint`, `vitest`, `vite build`, `npm audit`.
- End-to-End Browser: Playwright (`channel: chrome`) verifying public website routes, legal pages, auth protection, login screen, keyboard focus navigation, and zero horizontal overflow across `1440px`, `1280px`, `768px`, `390px`, and `375px` viewports.
- External Integration Tests Not Executed Live (credentials absent): live OpenAI/Gemini API calls, live Meta WhatsApp delivery, live SMTP delivery, live/sandbox Razorpay gateway HTTP round-trips.
