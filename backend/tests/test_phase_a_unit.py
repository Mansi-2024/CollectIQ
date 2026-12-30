"""Phase A regression tests: Financial math, ML provisioning & integrity, Gemini errors.

These tests run cleanly in-memory with zero external network calls or real customer data.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from ml.inference.predictor import (
    find_latest_trusted_artifact,
    normalize_artifact_dir,
    verify_artifact_integrity,
)

from app.agent.guardrails import validate_and_ground_extraction
from app.agent.providers.base import get_ai_status, provider_boundary
from app.agent.schemas.extraction import MessageAnalysisSchema, PromiseExtraction
from app.core.exceptions import CollectIQError
from app.modules.finance.cashflow_math import (
    WeeklyCashPeriodInput,
    compute_cashflow_projection,
    format_inr,
)


class TestFinancialMathRegressions:
    def test_mandatory_week1_week2_no_false_shortage_warning(self) -> None:
        """Section 7.2 mandatory fixture: negative Week 2 movement with positive balance."""
        as_of = date(2026, 12, 30)
        proj = compute_cashflow_projection(
            as_of_date=as_of,
            opening_cash=Decimal("320000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2026, 12, 30),
                    week_end=date(2027, 1, 5),
                    inflows=Decimal("754806.25"),
                    outflows=Decimal("38000.00"),
                ),
                WeeklyCashPeriodInput(
                    week=2,
                    week_start=date(2027, 1, 6),
                    week_end=date(2027, 1, 12),
                    inflows=Decimal("419406.73"),
                    outflows=Decimal("615000.00"),
                ),
            ],
        )

        w1, w2 = proj["weekly_forecast"]
        assert w1["closing_balance"] == "1036806.25"
        assert w1["shortfall_amount"] == "0.00"
        assert w1["is_shortfall"] is False

        assert w2["net_cash"] == "-195593.27"
        assert w2["closing_balance"] == "841212.98"
        assert w2["shortfall_amount"] == "0.00"
        assert w2["negative_movement"] is True
        assert w2["is_shortfall"] is False

        # MUST NOT emit a cash shortage warning solely due to negative weekly movement
        assert proj["shortfall_warnings"] == []
        assert proj["shortfalls"] == []
        assert proj["peak_shortfall_amount"] == "0.00"
        assert proj["first_shortfall_date"] is None

        # Separate informational movement warning IS emitted cleanly
        assert len(proj["movement_warnings"]) == 1
        assert proj["movement_warnings"][0]["severity"] == "info_negative_movement"
        assert "₹8,41,212.98" in proj["movement_warnings"][0]["message"]

    def test_mandatory_full_horizon_reconciliation(self) -> None:
        """Section 7.3 mandatory fixture: 3.2L + 18.5L - 23.11L = -1.41L."""
        proj = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=Decimal("320000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 1, 1),
                    week_end=date(2027, 1, 7),
                    inflows=Decimal("1000000.00"),
                    outflows=Decimal("1100000.00"),
                ),
                WeeklyCashPeriodInput(
                    week=2,
                    week_start=date(2027, 1, 8),
                    week_end=date(2027, 1, 14),
                    inflows=Decimal("850000.00"),
                    outflows=Decimal("1211000.00"),
                ),
            ],
        )
        assert proj["total_expected_inflow"] == "1850000.00"
        assert proj["total_upcoming_obligations"] == "2311000.00"
        assert proj["net_cash_movement"] == "-461000.00"
        assert proj["projected_closing_balance"] == "-141000.00"
        assert proj["closing_shortfall_amount"] == "141000.00"
        assert proj["reconciliation_verified"] is True

    def test_peak_shortfall_exceeds_closing_shortfall(self) -> None:
        """An earlier deeper shortage must NOT be forced to match the closing shortage."""
        proj = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=Decimal("100000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 1, 1),
                    week_end=date(2027, 1, 7),
                    inflows=Decimal("0.00"),
                    outflows=Decimal("400000.00"),
                ),
                WeeklyCashPeriodInput(
                    week=2,
                    week_start=date(2027, 1, 8),
                    week_end=date(2027, 1, 14),
                    inflows=Decimal("250000.00"),
                    outflows=Decimal("0.00"),
                ),
            ],
        )
        assert proj["peak_shortfall_amount"] == "300000.00"
        assert proj["closing_shortfall_amount"] == "50000.00"
        assert proj["first_shortfall_date"] == "2027-01-07"
        assert proj["minimum_projected_balance"] == "-300000.00"

    def test_intraweek_shortfall_and_same_day_ordering(self) -> None:
        """Daily walk catches mid-week shortage hidden by positive weekly close."""
        proj = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=Decimal("100000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 1, 1),
                    week_end=date(2027, 1, 7),
                    inflows=Decimal("300000.00"),
                    outflows=Decimal("250000.00"),
                ),
            ],
            daily_inflows={date(2027, 1, 5): Decimal("300000.00")},
            daily_outflows={date(2027, 1, 2): Decimal("250000.00")},
        )
        assert proj["precision"] == "daily"
        assert proj["same_day_ordering"] == "inflows_before_outflows"
        assert proj["projected_closing_balance"] == "150000.00"
        assert proj["closing_shortfall_amount"] == "0.00"
        assert proj["intraweek_shortfall_detected"] is True
        assert proj["peak_shortfall_amount"] == "150000.00"
        assert proj["first_shortfall_date"] == "2027-01-02"

        # Same-day ordering: inflows credited before outflows prevents false shortfall
        same_day = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=Decimal("0.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 1, 1),
                    week_end=date(2027, 1, 7),
                    inflows=Decimal("200000.00"),
                    outflows=Decimal("200000.00"),
                ),
            ],
            daily_inflows={date(2027, 1, 2): Decimal("200000.00")},
            daily_outflows={date(2027, 1, 2): Decimal("200000.00")},
        )
        assert same_day["peak_shortfall_amount"] == "0.00"
        assert same_day["intraweek_shortfall_detected"] is False

    def test_unknown_vs_explicit_zero_opening_cash(self) -> None:
        """Missing opening cash must stay 'unknown'; explicit 0.00 must be 'provided'."""
        periods = [
            WeeklyCashPeriodInput(
                week=1,
                week_start=date(2027, 1, 1),
                week_end=date(2027, 1, 7),
                inflows=Decimal("100000.00"),
                outflows=Decimal("150000.00"),
            ),
        ]
        unknown = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=None,
            weekly_periods=periods,
        )
        assert unknown["opening_cash"] is None
        assert unknown["opening_cash_status"] == "unknown"
        assert unknown["projected_closing_balance"] is None
        assert unknown["peak_shortfall_amount"] is None
        assert unknown["shortfall_warnings"] == []
        assert unknown["net_cash_movement"] == "-50000.00"

        explicit_zero = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=Decimal("0.00"),
            weekly_periods=periods,
        )
        assert explicit_zero["opening_cash"] == "0.00"
        assert explicit_zero["opening_cash_status"] == "provided"
        assert explicit_zero["projected_closing_balance"] == "-50000.00"
        assert explicit_zero["peak_shortfall_amount"] == "50000.00"
        assert len(explicit_zero["shortfall_warnings"]) == 1

    def test_minimum_cash_buffer_triggers_shortfall(self) -> None:
        proj = compute_cashflow_projection(
            as_of_date=date(2027, 1, 1),
            opening_cash=Decimal("200000.00"),
            minimum_cash_buffer=Decimal("150000.00"),
            weekly_periods=[
                WeeklyCashPeriodInput(
                    week=1,
                    week_start=date(2027, 1, 1),
                    week_end=date(2027, 1, 7),
                    inflows=Decimal("0.00"),
                    outflows=Decimal("100000.00"),
                ),
            ],
        )
        assert proj["projected_closing_balance"] == "100000.00"
        assert proj["peak_shortfall_amount"] == "50000.00"

    def test_indian_currency_formatting(self) -> None:
        assert format_inr(Decimal("149750.00")) == "₹1,49,750.00"
        assert format_inr(Decimal("-195593.27")) == "-₹1,95,593.27"
        assert format_inr(Decimal("1850000.00")) == "₹18,50,000.00"
        assert format_inr(Decimal("500")) == "₹500.00"


class TestMLProvisioningAndIntegrity:
    def test_windows_path_normalized_to_posix(self) -> None:
        raw = r"ml\artifacts\predictiq-20261229-052014"
        assert normalize_artifact_dir(raw) == "ml/artifacts/predictiq-20261229-052014"

    def test_trusted_bundled_artifact_exists_and_verifies_sha256(self) -> None:
        artifact = find_latest_trusted_artifact()
        assert artifact is not None
        assert (artifact / "model_bundle.joblib").exists()
        assert (artifact / "metadata.json").exists()
        meta = json.loads((artifact / "metadata.json").read_text(encoding="utf-8"))
        assert meta["artifact_sha256"]
        assert meta["artifact_dir"] == "ml/models/predictiq-v2-synthetic"
        verify_artifact_integrity(artifact)

    def test_tampered_artifact_sha256_rejected(self, tmp_path: Path) -> None:
        bundle = tmp_path / "model_bundle.joblib"
        bundle.write_bytes(b"tampered-bytes")
        meta = tmp_path / "metadata.json"
        meta.write_text(json.dumps({"artifact_sha256": "0" * 64}), encoding="utf-8")
        with pytest.raises(ValueError, match="integrity|mismatch|SHA-256"):
            verify_artifact_integrity(tmp_path)


class TestGeminiProviderClassification:
    @pytest.mark.parametrize(
        ("http_status", "expected_code"),
        [
            (401, "AI_INVALID_CREDENTIALS"),
            (403, "AI_INVALID_CREDENTIALS"),
            (404, "AI_MODEL_UNAVAILABLE"),
            (429, "AI_QUOTA"),
            (503, "AI_TEMPORARILY_UNAVAILABLE"),
        ],
    )
    def test_provider_boundary_classifies_http_errors(
        self, http_status: int, expected_code: str
    ) -> None:
        req = httpx.Request("POST", "https://example.invalid/generate")
        resp = httpx.Response(http_status, request=req)
        with pytest.raises(CollectIQError) as exc_info, provider_boundary():
            raise httpx.HTTPStatusError("err", request=req, response=resp)
        assert exc_info.value.code == expected_code

    def test_provider_boundary_classifies_timeout(self) -> None:
        with pytest.raises(CollectIQError) as exc_info, provider_boundary():
            raise httpx.ReadTimeout("timeout")
        assert exc_info.value.code == "AI_TIMEOUT"

    def test_ai_status_never_claims_connected_without_verify(self) -> None:
        class FakeSettings:
            llm_provider = "gemini"
            llm_model = "gemini-3.1-flash-lite"
            gemini_api_key = "fake-placeholder-not-real"
            llm_api_key = ""
            openai_api_key = ""
            llm_timeout_seconds = 10

        with patch("app.agent.providers.base.get_settings", return_value=FakeSettings()):
            st = get_ai_status(verify=False)
            assert st["configured"] is True
            assert st["status"] == "configured_unverified"
            assert st["status"] != "connected"


class TestFinancialAmountGrounding:
    """Section 1 regression tests: prevent hallucinated/inferred payment commitments."""

    def test_25k_tomorrow_rest_next_week_clears_inferred_remainder(self) -> None:
        raw = "25k tomorrow, rest next week"
        analysis = MessageAnalysisSchema(
            language="english",
            normalized_text=raw,
            intents=[],
            promises=[
                PromiseExtraction(
                    amount=Decimal("25000.00"),
                    raw_date_phrase="tomorrow",
                    is_partial=True,
                    requires_human_review=False,
                ),
                PromiseExtraction(
                    amount=Decimal("125000.00"),  # Hallucinated 150k - 25k!
                    raw_date_phrase="next week",
                    is_partial=True,
                    requires_human_review=False,
                ),
            ],
            requires_human_review=False,
        )
        grounded, report = validate_and_ground_extraction(
            analysis, raw, invoice_outstanding=Decimal("150000.00")
        )
        assert grounded.requires_human_review is True
        assert grounded.promises[0].amount == Decimal("25000.00")
        assert grounded.promises[0].amount_source == "explicit_text"
        assert grounded.promises[0].requires_human_review is True
        assert grounded.promises[1].amount is None
        assert grounded.promises[1].amount_source == "unspecified_removed_inferred"
        assert grounded.promises[1].calculated_balance_note is not None
        assert "150000.00" in grounded.promises[1].calculated_balance_note
        assert report["removed_inferred_amounts"] == ["125000.00"]

    def test_50_thousand_friday_and_balance_after_inspection(self) -> None:
        raw = "50 thousand Friday and balance after inspection"
        analysis = MessageAnalysisSchema(
            language="english",
            normalized_text=raw,
            promises=[
                PromiseExtraction(amount=Decimal("50000.00"), raw_date_phrase="Friday"),
                PromiseExtraction(amount=Decimal("100000.00"), raw_date_phrase="after inspection"),
            ],
        )
        grounded, report = validate_and_ground_extraction(
            analysis, raw, invoice_outstanding=Decimal("150000.00")
        )
        assert grounded.promises[0].amount == Decimal("50000.00")
        assert grounded.promises[1].amount is None
        assert grounded.promises[1].is_conditional is True
        assert report["has_conditional_cue"] is True
        assert report["removed_inferred_amounts"] == ["100000.00"]

    def test_30_hazaar_kal_baaki_baad_mein(self) -> None:
        raw = "30 hazaar kal, baaki baad mein"
        analysis = MessageAnalysisSchema(
            language="hinglish",
            normalized_text=raw,
            promises=[
                PromiseExtraction(amount=Decimal("30000.00"), raw_date_phrase="kal"),
                PromiseExtraction(amount=Decimal("70000.00"), raw_date_phrase="baad mein"),
            ],
        )
        grounded, report = validate_and_ground_extraction(
            analysis, raw, invoice_outstanding=Decimal("100000.00")
        )
        assert grounded.promises[0].amount == Decimal("30000.00")
        assert grounded.promises[1].amount is None
        assert report["has_remainder_cue"] is True
        assert report["removed_inferred_amounts"] == ["70000.00"]

    def test_20k_now_and_30k_on_monday_keeps_both_explicit(self) -> None:
        raw = "20k now and 30k on Monday"
        analysis = MessageAnalysisSchema(
            language="english",
            normalized_text=raw,
            promises=[
                PromiseExtraction(amount=Decimal("20000.00"), raw_date_phrase="now"),
                PromiseExtraction(amount=Decimal("30000.00"), raw_date_phrase="Monday"),
            ],
        )
        grounded, report = validate_and_ground_extraction(analysis, raw)
        assert [p.amount for p in grounded.promises] == [Decimal("20000.00"), Decimal("30000.00")]
        assert report["removed_inferred_amounts"] == []

    def test_full_payment_after_revised_invoice_stays_unverified_and_conditional(self) -> None:
        raw = "Full payment after revised invoice"
        analysis = MessageAnalysisSchema(
            language="english",
            normalized_text=raw,
            promises=[
                PromiseExtraction(amount=Decimal("150000.00"), raw_date_phrase="after revised"),
            ],
        )
        grounded, report = validate_and_ground_extraction(
            analysis, raw, invoice_outstanding=Decimal("150000.00")
        )
        assert grounded.promises[0].amount is None
        assert grounded.promises[0].is_conditional is True
        assert report["removed_inferred_amounts"] == ["150000.00"]

    def test_already_paid_50k_remaining_pending_reclassifies_historical_claim(self) -> None:
        raw = "Already paid 50k, remaining amount pending"
        analysis = MessageAnalysisSchema(
            language="english",
            normalized_text=raw,
            promises=[
                PromiseExtraction(amount=Decimal("50000.00")),
                PromiseExtraction(amount=Decimal("100000.00")),
            ],
        )
        grounded, report = validate_and_ground_extraction(
            analysis, raw, invoice_outstanding=Decimal("150000.00")
        )
        assert report["reclassified_historical_amounts"] == ["50000.00"]
        assert all(p.amount is None for p in grounded.promises)
        assert grounded.requires_human_review is True

    def test_refusal_payment_nahi_kar_paunga_suppresses_phantom_promise(self) -> None:
        raw = "Payment nahi kar paunga iss week"
        analysis = MessageAnalysisSchema(
            language="hinglish",
            normalized_text=raw,
            promises=[PromiseExtraction(amount=Decimal("150000.00"))],
        )
        grounded, report = validate_and_ground_extraction(analysis, raw)
        assert grounded.promises == []
        assert report["suppressed_non_commitment"] is True
        assert grounded.requires_human_review is True
