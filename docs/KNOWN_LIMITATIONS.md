# CollectIQ — Known Limitations

1. **External Integrations Not Connected Locally:** No live LLM (`OPENAI_API_KEY` / `GEMINI_API_KEY`), Meta WhatsApp Cloud API, SMTP Email/SMS, or Razorpay sandbox/live keys are present in this workspace. All adapters report `disconnected` honestly.
2. **Tesseract OCR Executable Missing:** Scanned image-only PDFs return `needs_ocr` until Tesseract is installed and `OCR_ENABLED=true`.
3. **Docker Desktop / WSL2 Not Installed:** Local dev uses portable Windows PostgreSQL `17.12` and Redis `8.12.2` via `scripts/dev-services.ps1`. `docker-compose.yml` is ready for Docker hosts (`postgres:17-alpine`, `redis:8-alpine`).
4. **HighRadius Public Benchmark Unlicensed:** Candidate repo `Hemanth9336/Invoice-Payment-Date-Prediction-Using-ML` has no explicit open license; `H2HBABBA2708.csv` is not bundled. PredictIQ metrics reflect the seeded **synthetic** MSME v2 dataset (`2.0.0-synthetic`).
5. **In-Memory Rate Limiter:** Suitable for single-instance deployment; replace with Redis-backed rate limiting when scaling horizontally.
6. **Legacy `.xls` Binary Files:** Not parsed directly; users are instructed to re-save as `.xlsx` or `.csv`.
7. **Bundle Chunk Size Notice:** Main Recharts vendor chunk stays >500 kB even after route-level `React.lazy` splitting; further vendor chunking is optional.
