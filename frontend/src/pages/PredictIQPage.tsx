import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Cpu, Play, TrendingUp } from "lucide-react";
import { useState } from "react";
import { Drawer } from "@/components/ui/Overlay";
import {
  Button,
  Card,
  InsightPanel,
  KpiCard,
  SearchInput,
  SectionHeader,
  TableShell,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { INVOICES_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import { formatINR, formatShortDate } from "@/utils/format";

interface RiskDriver {
  factor: string;
  label?: string;
  direction: string;
  contribution?: number;
  explanation_method?: string;
  message: string;
}

interface RiskItem {
  invoice_id: string;
  invoice_number: string;
  customer_name: string;
  due_date: string;
  days_past_due?: number;
  is_already_overdue?: boolean;
  prediction_scope?: "pre_due_late_risk" | "overdue_remaining_delay";
  active_dispute_category?: string | null;
  latest_promise?: {
    status: string;
    promised_amount: string | null;
    expected_payment_date: string | null;
  } | null;
  recommended_action?: string;
  eligibility_note?: string;
  outstanding_amount: string;
  late_probability: number;
  collection_priority_score?: number;
  priority_rank?: number;
  risk_tier: "high" | "medium" | "low";
  expected_delay_days: number;
  p10_delay_days: number;
  p50_delay_days: number;
  p90_delay_days: number;
  insufficient_history: boolean;
  settled_history_count: number;
  top_drivers: RiskDriver[];
  predicted_at?: string;
}

interface RiskResponse {
  has_active_model: boolean;
  availability?: {
    status: string;
    message?: string;
  };
  model_version: string | null;
  dataset_source: string | null;
  high_risk_count: number;
  medium_risk_count: number;
  low_risk_count: number;
  already_overdue_count?: number;
  insufficient_history_count?: number;
  items: RiskItem[];
}

interface EvalResponse {
  has_active_model: boolean;
  active_model: {
    version_tag: string;
    dataset_source: string;
    classifier_algorithm: string;
    regressor_algorithm: string;
    calibration_method: string;
    train_window_start: string | null;
    train_window_end: string | null;
    test_window_start: string | null;
    test_window_end: string | null;
    metrics_json: {
      classifier_test_calibrated?: {
        roc_auc: number | null;
        pr_auc: number | null;
        brier_score: number;
        precision: number;
        recall: number;
        specificity?: number;
        f1: number;
        threshold?: number;
        flagged_rate?: number;
      };
      calibration_diagnostics?: {
        ece?: number;
      };
      top_k_operational?: Record<
        string,
        {
          review_count: number;
          precision_at_k: number;
          recall_at_k: number;
          lift_at_k: number;
        }
      >;
      regressor_test?: {
        mae: number;
        rmse: number;
        median_ae: number;
        p10_p90_interval_coverage: number;
      };
    };
  } | null;
}

export function PredictIQPage() {
  const { role, canWrite } = useAuth();
  const queryClient = useQueryClient();
  const isAdmin = role === "owner" || role === "admin";
  const [tierFilter, setTierFilter] = useState<"all" | "high" | "medium" | "low" | "cold_start">(
    "all",
  );
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<RiskItem | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  const riskQuery = useQuery({
    queryKey: ["predictiq-risk"],
    queryFn: () => apiRequest<RiskResponse>("/api/v1/predictiq/risk"),
  });

  const evalQuery = useQuery({
    queryKey: ["predictiq-evals"],
    queryFn: () => apiRequest<EvalResponse>("/api/v1/predictiq/evaluations"),
  });

  const trainMutation = useMutation({
    mutationFn: () => apiRequest("/api/v1/predictiq/train", { method: "POST" }),
    onSuccess: () => {
      setActionErr(null);
      setActionMsg("Payment risk model updated and ready to use.");
      queryClient.invalidateQueries({ queryKey: ["predictiq-risk"] });
      queryClient.invalidateQueries({ queryKey: ["predictiq-evals"] });
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Training failed."),
  });

  const scoreMutation = useMutation({
    mutationFn: () => apiRequest("/api/v1/predictiq/score", { method: "POST" }),
    onSuccess: () => {
      setActionErr(null);
      setActionMsg("Payment risk updated for all open invoices.");
      queryClient.invalidateQueries({ queryKey: ["predictiq-risk"] });
      queryClient.invalidateQueries({ queryKey: ["cashiq-forecast"] });
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Scoring failed."),
  });

  const risk = riskQuery.data;
  const activeModel = evalQuery.data?.active_model;
  const calMetrics = activeModel?.metrics_json?.classifier_test_calibrated;
  const regMetrics = activeModel?.metrics_json?.regressor_test;

  const q = search.trim().toLowerCase();
  const filteredItems = (risk?.items ?? []).filter((item) => {
    if (tierFilter === "cold_start" && !item.insufficient_history) return false;
    if (tierFilter !== "all" && tierFilter !== "cold_start" && item.risk_tier !== tierFilter) {
      return false;
    }
    if (
      q &&
      !item.invoice_number.toLowerCase().includes(q) &&
      !item.customer_name.toLowerCase().includes(q)
    ) {
      return false;
    }
    return true;
  });

  return (
    <WorkspaceLayout
      title="Payment risk"
      subtitle="See which open invoices are likely to be paid late and why"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Invoices", to: "/invoices" },
        { label: "Payment risk" },
      ]}
      actions={
        <>
          {isAdmin && (
            <Button
              variant="secondary"
              size="md"
              onClick={() => trainMutation.mutate()}
              disabled={trainMutation.isPending}
            >
              <Cpu className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
              {trainMutation.isPending ? "Updating…" : "Update model"}
            </Button>
          )}
          {canWrite && risk?.has_active_model && (
            <Button
              variant="primary"
              size="md"
              onClick={() => scoreMutation.mutate()}
              disabled={scoreMutation.isPending}
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {scoreMutation.isPending ? "Checking…" : "Refresh risk"}
            </Button>
          )}
        </>
      }
    >
      <SectionSubNav ariaLabel="Invoices sections" items={INVOICES_SUBNAV} />
      <div className="space-y-5">
        {actionErr && <ErrorBanner message={actionErr} />}
        {actionMsg && <ToastBanner message={actionMsg} onDismiss={() => setActionMsg(null)} />}

        {activeModel && (
          <InsightPanel tone="info" title="About these payment delay estimates">
            Estimates use historical payment patterns to highlight invoices that may be paid late.
            Source: <strong>{activeModel.dataset_source}</strong> (sample benchmark — actual buyer
            behaviour can vary). Always review supporting evidence before acting.
          </InsightPanel>
        )}

        {riskQuery.isLoading && <SkeletonTable rows={5} cols={6} />}
        {riskQuery.isError && (
          <ErrorBanner
            message={
              riskQuery.error instanceof Error
                ? riskQuery.error.message
                : "Could not load payment risk data."
            }
            onRetry={() => riskQuery.refetch()}
          />
        )}

        {risk && !risk.has_active_model && (
          <EmptyState
            icon={<TrendingUp className="h-5 w-5" aria-hidden="true" />}
            title={
              risk.availability?.status === "ready_to_register"
                ? "Preparing payment predictions"
                : risk.availability?.status === "historical_fallback"
                  ? "Using historical payment estimates"
                  : "Prediction service temporarily unavailable"
            }
            description={
              risk.availability?.message ??
              "Payment risk estimates are not available right now. Your historical customer payment averages are still used in Cash Flow."
            }
            action={
              isAdmin ? (
                <Button
                  variant="primary"
                  size="md"
                  onClick={() => trainMutation.mutate()}
                  disabled={trainMutation.isPending}
                >
                  {trainMutation.isPending ? "Activating…" : "Refresh predictions"}
                </Button>
              ) : undefined
            }
          />
        )}

        {risk?.has_active_model && (
          <>
            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <KpiCard
                label="Already overdue"
                value={risk.already_overdue_count ?? 0}
                tone={(risk.already_overdue_count ?? 0) > 0 ? "danger" : "default"}
                meta="Observed past due date"
              />
              <KpiCard
                label="Upcoming high risk"
                value={risk.high_risk_count}
                tone="danger"
                meta="Future bills likely to pay late"
              />
              <KpiCard
                label="Upcoming medium risk"
                value={risk.medium_risk_count}
                tone="warning"
                meta="Monitor before due date"
              />
              <KpiCard
                label="Upcoming low risk"
                value={risk.low_risk_count}
                tone="success"
                meta="Usually pays on time"
              />
            </section>

            {isAdmin && calMetrics && regMetrics && (
              <Card>
                <SectionHeader
                  title="Chronological Hold-Out Evaluation (Admin Diagnostics)"
                  description="Out-of-time test split metrics reported directly from the active model artifact."
                />
                <dl className="grid grid-cols-2 divide-x divide-y divide-[#E2E8F0] text-xs sm:grid-cols-4 sm:divide-y-0 lg:grid-cols-8">
                  {[
                    ["ROC-AUC", calMetrics.roc_auc ?? "—"],
                    ["PR-AUC", calMetrics.pr_auc ?? "—"],
                    ["Brier", calMetrics.brier_score],
                    ["Precision", calMetrics.precision],
                    ["Recall", calMetrics.recall],
                    ["Specificity", calMetrics.specificity ?? "—"],
                    ["ECE", activeModel?.metrics_json?.calibration_diagnostics?.ece ?? "—"],
                    ["MAE (days)", regMetrics.mae],
                    ["RMSE (days)", regMetrics.rmse],
                    ["P10–P90 Cov.", `${Math.round(regMetrics.p10_p90_interval_coverage * 100)}%`],
                  ].map(([label, val]) => (
                    <div key={String(label)} className="px-4 py-3">
                      <dt className="text-[#64748B]">{label}</dt>
                      <dd className="tabular-nums mt-1 text-sm font-semibold text-[#0F172A]">
                        {val}
                      </dd>
                    </div>
                  ))}
                </dl>
              </Card>
            )}

            {isAdmin && activeModel?.metrics_json?.top_k_operational && (
              <Card>
                <SectionHeader
                  title="Top-K Operational Review Lift (Admin Diagnostics)"
                  description="Out-of-time test performance when reviewing only the highest-ranked fraction of invoices."
                />
                <div className="grid grid-cols-1 divide-y divide-[#E2E8F0] text-xs sm:grid-cols-3 sm:divide-x sm:divide-y-0">
                  {Object.entries(activeModel.metrics_json.top_k_operational).map(([k, stats]) => (
                    <div key={k} className="px-5 py-3.5">
                      <p className="font-semibold text-[#0F172A] uppercase">
                        {k.replace("top_", "Top ").replace("pct", "%")} ({stats.review_count} bills)
                      </p>
                      <p className="tabular-nums mt-1 text-[#475569]">
                        Precision{" "}
                        <strong className="text-[#0F172A]">
                          {(stats.precision_at_k * 100).toFixed(1)}%
                        </strong>{" "}
                        · Recall{" "}
                        <strong className="text-[#0F172A]">
                          {(stats.recall_at_k * 100).toFixed(1)}%
                        </strong>{" "}
                        · Lift <strong className="text-[#2563EB]">{stats.lift_at_k}x</strong>
                      </p>
                    </div>
                  ))}
                </div>
              </Card>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <SearchInput
                  value={search}
                  onChange={setSearch}
                  placeholder="Search invoice # or customer"
                  className="w-full sm:w-64"
                />
                <div className="inline-flex flex-wrap rounded-md border border-[#E2E8F0] bg-white p-0.5 text-xs">
                  {(
                    [
                      ["all", "All"],
                      ["high", "High"],
                      ["medium", "Medium"],
                      ["low", "Low"],
                      ["cold_start", "Low History"],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setTierFilter(id)}
                      className={`rounded px-2.5 py-1 font-medium transition-colors ${
                        tierFilter === id
                          ? "bg-[#EFF6FF] text-[#2563EB]"
                          : "text-[#64748B] hover:text-[#0F172A]"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <span className="tabular-nums text-xs text-[#64748B]">
                {filteredItems.length} scored bills
              </span>
            </div>

            {filteredItems.length === 0 ? (
              <EmptyState
                title="No matching scored invoices"
                description="Click 'Score Open Invoices' to run inference against current open receivables, or adjust your filters."
              />
            ) : (
              <TableShell>
                <table className="w-full min-w-[880px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Invoice / Customer</th>
                      <th className="px-4 py-3">Due</th>
                      <th className="px-4 py-3 text-right">Outstanding</th>
                      <th className="px-4 py-3 text-right">Status / Risk</th>
                      <th className="px-4 py-3">Timing / Context</th>
                      <th className="px-4 py-3">Recommended action</th>
                      <th className="px-4 py-3">Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {filteredItems.map((item) => (
                      <tr key={item.invoice_id} className="align-top hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => setSelected(item)}
                            className="text-left font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                          >
                            {item.invoice_number}
                          </button>
                          <p className="text-[#64748B]">{item.customer_name}</p>
                        </td>
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(item.due_date)}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                          {formatINR(item.outstanding_amount)}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right">
                          {item.is_already_overdue ? (
                            <div>
                              <StatusBadge
                                status="overdue"
                                label={`${item.days_past_due ?? 0}d overdue`}
                              />
                              <p className="mt-1 text-[10px] text-[#64748B]">Observed overdue</p>
                            </div>
                          ) : (
                            <>
                              <span className="font-semibold text-[#0F172A]">
                                {(item.late_probability * 100).toFixed(1)}%
                              </span>
                              <div className="mt-1 ml-auto h-1.5 w-16 overflow-hidden rounded-full bg-[#E2E8F0]">
                                <div
                                  className={`h-full ${
                                    item.risk_tier === "high"
                                      ? "bg-[#DC2626]"
                                      : item.risk_tier === "medium"
                                        ? "bg-[#D97706]"
                                        : "bg-[#16A34A]"
                                  }`}
                                  style={{
                                    width: `${Math.min(100, item.late_probability * 100)}%`,
                                  }}
                                />
                              </div>
                            </>
                          )}
                        </td>
                        <td className="px-4 py-3 text-[#475569]">
                          {item.is_already_overdue ? (
                            <div className="space-y-0.5 text-[11px]">
                              <p className="font-medium text-[#B91C1C]">
                                {item.days_past_due ?? 0} days overdue
                              </p>
                              {item.active_dispute_category && (
                                <p className="text-[#B91C1C]">
                                  Issue: {item.active_dispute_category.replace(/_/g, " ")}
                                </p>
                              )}
                              {item.latest_promise && (
                                <p className="text-[#1D4ED8]">
                                  Promise ({item.latest_promise.status.replace(/_/g, " ")})
                                  {item.latest_promise.promised_amount
                                    ? `: ${formatINR(item.latest_promise.promised_amount)}`
                                    : ""}
                                </p>
                              )}
                              {!item.active_dispute_category && !item.latest_promise && (
                                <p className="text-[#64748B]">No active promise or issue</p>
                              )}
                            </div>
                          ) : (
                            <div className="tabular-nums text-right">
                              {item.p10_delay_days.toFixed(0)}d to {item.p90_delay_days.toFixed(0)}d
                              <span className="block text-[10px] text-[#64748B]">
                                Est. +{item.expected_delay_days.toFixed(1)}d after due
                              </span>
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          {item.is_already_overdue ? (
                            <span className="text-[11px] font-medium text-[#0F172A]">
                              {item.recommended_action ?? "Follow up on overdue balance"}
                            </span>
                          ) : (
                            <>
                              <StatusBadge status={item.risk_tier} />
                              {item.insufficient_history && (
                                <span className="mt-1 flex items-center gap-1 text-[10px] text-[#B45309]">
                                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                                  More history needed ({item.settled_history_count})
                                </span>
                              )}
                            </>
                          )}
                        </td>
                        <td className="max-w-xs px-4 py-3 text-[#64748B]">
                          {item.is_already_overdue
                            ? item.recommended_action && item.top_drivers[0]?.message
                              ? "Click invoice to view historical factors"
                              : "—"
                            : (item.top_drivers[0]?.message ?? "—")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </>
        )}
      </div>

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected?.invoice_number ?? "Prediction Details"}
        subtitle={
          selected ? `${selected.customer_name} · Due ${formatShortDate(selected.due_date)}` : ""
        }
        widthClass="max-w-lg"
      >
        {selected && (
          <div className="space-y-5 text-xs">
            <div className="flex items-center justify-between">
              <StatusBadge status={selected.risk_tier} />
              <span className="tabular-nums font-semibold text-[#0F172A]">
                {formatINR(selected.outstanding_amount)}
              </span>
            </div>
            {selected.is_already_overdue ? (
              <div className="space-y-3">
                <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] p-4">
                  <p className="text-[#991B1B]">Observed overdue status</p>
                  <p className="tabular-nums mt-1 text-lg font-bold text-[#B91C1C]">
                    {selected.days_past_due ?? 0} days overdue
                  </p>
                  <p className="mt-1 text-[11px] text-[#7F1D1D]">
                    Recommended next step:{" "}
                    <strong>{selected.recommended_action ?? "Follow up with buyer"}</strong>
                  </p>
                </div>
                <details className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                  <summary className="cursor-pointer font-semibold text-[#475569]">
                    Historical pre-due estimate (for reference only)
                  </summary>
                  <p className="mt-2 text-[#64748B]">
                    Original model estimate before due date: {selected.p10_delay_days.toFixed(0)}d
                    to {selected.p90_delay_days.toFixed(0)}d delay (this is <strong>not</strong> the
                    remaining expected delay).
                  </p>
                </details>
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <p className="text-[#64748B]">Late payment likelihood</p>
                    <p className="tabular-nums mt-1 text-lg font-bold text-[#0F172A]">
                      {(selected.late_probability * 100).toFixed(1)}%
                    </p>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <p className="text-[#64748B]">Expected delay after due date</p>
                    <p className="tabular-nums mt-1 text-lg font-bold text-[#0F172A]">
                      {selected.expected_delay_days.toFixed(1)} days
                    </p>
                  </div>
                </div>
                <div className="rounded-md border border-[#E2E8F0] p-4">
                  <p className="font-semibold text-[#0F172A]">Typical timing range</p>
                  <dl className="mt-2 grid grid-cols-3 gap-2 text-center">
                    <div className="rounded bg-[#F8FAFC] p-2">
                      <dt className="text-[10px] text-[#64748B]">Earlier</dt>
                      <dd className="tabular-nums font-semibold text-[#0F172A]">
                        {selected.p10_delay_days.toFixed(0)}d
                      </dd>
                    </div>
                    <div className="rounded bg-[#EFF6FF] p-2">
                      <dt className="text-[10px] text-[#2563EB]">Most likely</dt>
                      <dd className="tabular-nums font-semibold text-[#2563EB]">
                        {selected.p50_delay_days.toFixed(0)}d
                      </dd>
                    </div>
                    <div className="rounded bg-[#F8FAFC] p-2">
                      <dt className="text-[10px] text-[#64748B]">Conservative</dt>
                      <dd className="tabular-nums font-semibold text-[#0F172A]">
                        {selected.p90_delay_days.toFixed(0)}d
                      </dd>
                    </div>
                  </dl>
                </div>
              </>
            )}
            {selected.insufficient_history && (
              <InsightPanel tone="warning" title="Insufficient Customer History">
                Only {selected.settled_history_count} settled invoice(s) exist for this buyer (&lt;
                3 required). Treat this prediction cautiously.
              </InsightPanel>
            )}
            <div>
              <h3 className="mb-2 font-heading text-xs font-semibold text-[#0F172A]">
                Reported Contributing Factors
              </h3>
              {selected.top_drivers.length === 0 ? (
                <p className="text-[#64748B]">No drivers reported for this prediction.</p>
              ) : (
                <ul className="space-y-2">
                  {selected.top_drivers.map((d, i) => (
                    <li key={i} className="rounded-md border border-[#E2E8F0] px-3 py-2">
                      <div className="flex items-center justify-between gap-2">
                        <p className="font-medium text-[#0F172A] capitalize">
                          {d.label ?? d.factor.replace(/_/g, " ")}
                        </p>
                        {typeof d.contribution === "number" && (
                          <span
                            className={`tabular-nums text-[10px] font-semibold ${
                              d.contribution > 0 ? "text-[#DC2626]" : "text-[#16A34A]"
                            }`}
                          >
                            {d.contribution > 0 ? "+" : ""}
                            {d.contribution.toFixed(3)}
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-[#475569]">{d.message}</p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </Drawer>
    </WorkspaceLayout>
  );
}
