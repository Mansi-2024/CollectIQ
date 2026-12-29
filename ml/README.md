# CollectIQ ML Workspace

This directory houses CollectIQ's predictive intelligence pipelines (**PredictIQ**,
**CustomerIQ**, and **CashIQ**).

## Structure

- `datasets/` — Data loading and validation adapters (reads from `../datasets/`).
- `features/` — Leak-free feature engineering pipelines respecting snapshot time `T`.
- `training/` — Reproducible, seeded model training scripts (temporal splits only).
- `inference/` — Versioned artifact loading and strict schema-validated inference.
- `evaluation/` — Calibration, ROC-AUC, PR-AUC, Brier, MAE, RMSE, slice, and drift diagnostics.
- `artifacts/` — Versioned model artifacts and metadata JSON (excluded from Git).

> **Status:** `Configured` (directory layout only). Training and inference pipelines are
> `Planned` for Prompt 3. See `docs/DATASET_STRATEGY.md` and
> `.agents/skills/collectiq-data-ml/SKILL.md`.
