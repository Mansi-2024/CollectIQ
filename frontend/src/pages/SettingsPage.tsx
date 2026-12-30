import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Circle,
  Download,
  ExternalLink,
  Lock,
  PauseCircle,
  PlugZap,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Button,
  Card,
  Field,
  Input,
  InsightPanel,
  KpiCard,
  SectionHeader,
  Select,
  TableShell,
  Tabs,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { ErrorBanner, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { LoadDemoWorkspaceCard } from "@/features/demo/DemoWorkspaceControls";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, PaginatedResponse } from "@/types/api";
import { formatShortDate } from "@/utils/format";

interface CollectionPolicy {
  preferred_channel: string;
  reminder_tone: string;
  max_reminders_per_week: number;
  quiet_hours_start: string;
  quiet_hours_end: string;
  auto_pause_on_dispute: boolean;
  require_approval_for_all_actions: boolean;
  default_link_expiry_hours: number;
}

interface DiagnosticItem {
  status: string;
  message?: string;
  provider?: string;
  model?: string | null;
  mode?: string;
  version_tag?: string | null;
  live_mode_disabled?: boolean;
  missing_requirements?: string[];
}

interface IntegrationsResp {
  whatsapp: { status: string; missing_requirements?: string[] };
  email: { status: string };
  sms: { status: string };
  diagnostics?: {
    postgresql: DiagnosticItem;
    redis: DiagnosticItem;
    celery_worker: DiagnosticItem;
    gemini: DiagnosticItem;
    payment_risk_model: DiagnosticItem;
    razorpay_test_mode: DiagnosticItem;
    razorpay_webhook: DiagnosticItem;
    whatsapp: DiagnosticItem;
    smtp: DiagnosticItem;
    sms: DiagnosticItem;
    ocr: DiagnosticItem;
  };
}

interface SimulatorStatus {
  provider: string;
  payment_mode: string;
  simulator_enabled: boolean;
  is_demo_workspace: boolean;
  can_create_links: boolean;
  status_label: string;
  message: string;
}

interface RazorpayStatus {
  provider: string;
  mode: string;
  credential_source: string;
  key_id_masked: string;
  webhook_secret_configured: boolean;
  live_mode_disabled: boolean;
  status: string;
  status_label: string;
  message: string;
}

interface AIStatus {
  configured: boolean;
  status?: string;
  provider: string;
  model: string | null;
  message: string;
}

interface IngestionCaps {
  supported_formats: string[];
  ocr_available: boolean;
}

interface OnboardingResp {
  completed_steps: number;
  total_steps: number;
  completion_pct: number;
  steps: Array<{ id: string; label: string; done: boolean; route: string }>;
}

interface AutomationStatusResp {
  paused: boolean;
  pause_reason: string | null;
  unattended_sending_enabled: boolean;
  note: string;
}

interface PortalTokenItem {
  jti: string;
  customer_id: string;
  customer_name: string;
  issued_at: string;
  expires_at: string;
  status: string;
}

interface SaasOverviewResp {
  billing_active: boolean;
  pricing_status: string;
  disclaimer: string;
  usage: Record<string, number>;
  plan_hypotheses: Array<{
    tier: string;
    price_inr_monthly: number;
    limits: Record<string, number>;
    features: string[];
  }>;
}

export function SettingsPage() {
  const { organization, user, role, canWrite } = useAuth();
  const isAdmin = role === "owner" || role === "admin";
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<
    "org" | "onboarding" | "policy" | "automation" | "portal" | "integrations" | "plan"
  >("org");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [draft, setDraft] = useState<CollectionPolicy | null>(null);

  const [pauseReason, setPauseReason] = useState("");
  const [profileLegalName, setProfileLegalName] = useState(organization?.legal_name ?? "");
  const [profileGstin, setProfileGstin] = useState(organization?.gstin ?? "");
  const [profileTerms, setProfileTerms] = useState(
    String(organization?.default_credit_terms_days ?? 30),
  );
  const [portalCustId, setPortalCustId] = useState("");
  const [portalHours, setPortalHours] = useState("72");
  const [issuedPortalPath, setIssuedPortalPath] = useState<string | null>(null);
  const [supportSubject, setSupportSubject] = useState("");
  const [supportMessage, setSupportMessage] = useState("");

  const policyQuery = useQuery({
    queryKey: ["collections-policy"],
    queryFn: () => apiRequest<CollectionPolicy>("/api/v1/collections/policy"),
  });

  const onboardingQuery = useQuery({
    queryKey: ["onboarding-status"],
    queryFn: () => apiRequest<OnboardingResp>("/api/v1/onboarding/status"),
    enabled: tab === "onboarding",
  });

  const automationQuery = useQuery({
    queryKey: ["automation-status"],
    queryFn: () => apiRequest<AutomationStatusResp>("/api/v1/automation/status"),
    enabled: tab === "automation",
  });

  const portalTokensQuery = useQuery({
    queryKey: ["portal-tokens"],
    queryFn: () => apiRequest<PortalTokenItem[]>("/api/v1/portal/tokens"),
    enabled: tab === "portal",
  });

  const customersQuery = useQuery({
    queryKey: ["portal-customers"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: tab === "portal",
  });

  const saasQuery = useQuery({
    queryKey: ["saas-overview"],
    queryFn: () => apiRequest<SaasOverviewResp>("/api/v1/saas/overview"),
    enabled: tab === "plan",
  });

  const integQuery = useQuery({
    queryKey: ["integrations-status"],
    queryFn: () => apiRequest<IntegrationsResp>("/api/v1/integrations/status"),
    enabled: tab === "integrations",
  });

  const rzpQuery = useQuery({
    queryKey: ["recoveriq-config"],
    queryFn: () => apiRequest<RazorpayStatus>("/api/v1/recoveriq/config"),
    enabled: tab === "integrations",
  });

  const simStatusQuery = useQuery({
    queryKey: ["simulator-status-settings"],
    queryFn: () => apiRequest<SimulatorStatus>("/api/v1/simulator/status"),
    enabled: tab === "integrations",
  });

  const [verifyAiResult, setVerifyAiResult] = useState<AIStatus | null>(null);
  const [verifyingAi, setVerifyingAi] = useState(false);

  async function verifyAiConnection() {
    setVerifyingAi(true);
    setErrMsg(null);
    try {
      const res = await apiRequest<AIStatus>("/api/v1/agentiq/status?verify=true");
      setVerifyAiResult(res);
      queryClient.invalidateQueries({ queryKey: ["agentiq-status"] });
      queryClient.invalidateQueries({ queryKey: ["integrations-status"] });
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Could not verify AI connection.");
    } finally {
      setVerifyingAi(false);
    }
  }

  const aiQuery = useQuery({
    queryKey: ["agentiq-status"],
    queryFn: () => apiRequest<AIStatus>("/api/v1/agentiq/status"),
    enabled: tab === "integrations",
  });

  const capsQuery = useQuery({
    queryKey: ["ingestion-capabilities"],
    queryFn: () => apiRequest<IngestionCaps>("/api/v1/imports/capabilities"),
    enabled: tab === "integrations",
  });

  useEffect(() => {
    if (policyQuery.data && !draft) {
      setDraft(policyQuery.data);
    }
  }, [policyQuery.data, draft]);

  const saveProfileMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/organization/profile", {
        method: "PATCH",
        body: JSON.stringify({
          legal_name: profileLegalName || null,
          gstin: profileGstin || null,
          default_credit_terms_days: Number(profileTerms) || 30,
        }),
      }),
    onSuccess: () => {
      setErrMsg(null);
      setFeedback("Business profile & GSTIN updated.");
      queryClient.invalidateQueries({ queryKey: ["onboarding-status"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to update profile."),
  });

  const savePolicyMutation = useMutation({
    mutationFn: () =>
      apiRequest<CollectionPolicy>("/api/v1/collections/policy", {
        method: "PATCH",
        body: JSON.stringify(draft),
      }),
    onSuccess: (updated) => {
      setDraft(updated);
      setErrMsg(null);
      setFeedback("Collection policy updated.");
      queryClient.setQueryData(["collections-policy"], updated);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to save policy."),
  });

  const togglePauseMutation = useMutation({
    mutationFn: (paused: boolean) =>
      apiRequest<{ paused: boolean; reason: string }>("/api/v1/automation/pause", {
        method: "POST",
        body: JSON.stringify({ paused, reason: pauseReason }),
      }),
    onSuccess: (res) => {
      setPauseReason("");
      setErrMsg(null);
      setFeedback(res.paused ? "Emergency automation pause enabled." : "Automation pause lifted.");
      queryClient.invalidateQueries({ queryKey: ["automation-status"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Action failed."),
  });

  const issuePortalMutation = useMutation({
    mutationFn: () =>
      apiRequest<{ portal_path: string; customer_name: string }>("/api/v1/portal/tokens", {
        method: "POST",
        body: JSON.stringify({
          customer_id: portalCustId,
          expires_hours: Number(portalHours) || 72,
        }),
      }),
    onSuccess: (res) => {
      setIssuedPortalPath(res.portal_path);
      setErrMsg(null);
      setFeedback(`Issued scoped buyer portal link for ${res.customer_name}.`);
      queryClient.invalidateQueries({ queryKey: ["portal-tokens"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to issue link."),
  });

  const revokePortalMutation = useMutation({
    mutationFn: (jti: string) => apiRequest(`/api/v1/portal/tokens/${jti}`, { method: "DELETE" }),
    onSuccess: () => {
      setFeedback("Portal access token revoked immediately.");
      queryClient.invalidateQueries({ queryKey: ["portal-tokens"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to revoke token."),
  });

  const supportMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/organization/support", {
        method: "POST",
        body: JSON.stringify({
          category: "pilot_feedback",
          subject: supportSubject,
          message: supportMessage,
        }),
      }),
    onSuccess: () => {
      setSupportSubject("");
      setSupportMessage("");
      setFeedback("Support / pilot feedback recorded in workspace audit trail.");
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to submit feedback."),
  });

  async function downloadOrgExport() {
    try {
      const data = await apiRequest<Record<string, unknown>>("/api/v1/organization/export");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "collectiq-organization-export.json";
      a.click();
      URL.revokeObjectURL(url);
      setFeedback("Organization data export downloaded (DPDP portability).");
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Export failed.");
    }
  }

  return (
    <WorkspaceLayout
      title="Settings"
      subtitle="Business profile, setup checklist, reminder rules, customer portal links, connected apps, and data export"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Settings" }]}
    >
      <div className="space-y-5">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {errMsg && <ErrorBanner message={errMsg} />}

        <Tabs
          ariaLabel="Settings sections"
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "org", label: "Business profile" },
            { id: "onboarding", label: "Setup checklist" },
            { id: "policy", label: "Reminder rules" },
            { id: "automation", label: "Safety pause" },
            { id: "portal", label: "Customer portal" },
            { id: "integrations", label: "Connected apps" },
            { id: "plan", label: "Plans & usage" },
          ]}
        />

        {tab === "org" && (
          <div className="space-y-4">
            <LoadDemoWorkspaceCard compact />
            <Card>
              <SectionHeader
                title="Business profile"
                description="Active tenant boundary and authenticated user access level."
                actions={
                  isAdmin && (
                    <Button variant="secondary" onClick={downloadOrgExport}>
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      Export Org Data (JSON)
                    </Button>
                  )
                }
              />
              <dl className="grid grid-cols-1 gap-4 p-5 text-xs sm:grid-cols-2 lg:grid-cols-3">
                {[
                  ["Organization Name", organization?.name ?? "—"],
                  ["Legal Name", organization?.legal_name ?? "—"],
                  ["GSTIN", organization?.gstin ?? "Not provided"],
                  ["Default Currency", organization?.default_currency ?? "INR"],
                  ["Business Timezone", organization?.timezone ?? "Asia/Kolkata"],
                  ["Default Credit Terms", `${organization?.default_credit_terms_days ?? 30} days`],
                  ["Signed-in User", `${user?.full_name ?? "—"} (${user?.email ?? ""})`],
                  ["Role", role ?? "member"],
                ].map(([label, val]) => (
                  <div
                    key={String(label)}
                    className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5"
                  >
                    <dt className="text-[#64748B]">{label}</dt>
                    <dd className="mt-1 font-semibold text-[#0F172A] capitalize">{val}</dd>
                  </div>
                ))}
              </dl>
              {isAdmin && (
                <div className="border-t border-[#E2E8F0] p-5 text-xs">
                  <p className="mb-3 font-semibold text-[#0F172A]">
                    Update Business Profile &amp; GSTIN
                  </p>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <Field label="Legal Name" htmlFor="org-legal">
                      <Input
                        id="org-legal"
                        value={profileLegalName}
                        onChange={(e) => setProfileLegalName(e.target.value)}
                        placeholder="Registered legal entity name"
                      />
                    </Field>
                    <Field label="GSTIN (Optional)" htmlFor="org-gstin">
                      <Input
                        id="org-gstin"
                        maxLength={15}
                        value={profileGstin}
                        onChange={(e) => setProfileGstin(e.target.value.toUpperCase())}
                        placeholder="27AABCU9603R1ZM"
                      />
                    </Field>
                    <Field label="Default Credit Days" htmlFor="org-terms">
                      <Input
                        id="org-terms"
                        type="number"
                        min={0}
                        max={365}
                        value={profileTerms}
                        onChange={(e) => setProfileTerms(e.target.value)}
                      />
                    </Field>
                  </div>
                  <div className="mt-3 flex justify-end">
                    <Button
                      variant="primary"
                      size="md"
                      disabled={saveProfileMutation.isPending}
                      onClick={() => saveProfileMutation.mutate()}
                    >
                      {saveProfileMutation.isPending ? "Saving…" : "Save Business Profile"}
                    </Button>
                  </div>
                </div>
              )}
            </Card>
          </div>
        )}

        {tab === "onboarding" && (
          <Card>
            <SectionHeader
              title="Guided Pilot Onboarding Checklist"
              description="Core features work even before optional integrations (LLM, WhatsApp, Razorpay) are connected."
              actions={
                onboardingQuery.data && (
                  <span className="tabular-nums rounded bg-[#EFF6FF] px-2.5 py-1 text-xs font-semibold text-[#2563EB]">
                    {onboardingQuery.data.completed_steps}/{onboardingQuery.data.total_steps} (
                    {onboardingQuery.data.completion_pct}%)
                  </span>
                )
              }
            />
            <div className="divide-y divide-[#E2E8F0]">
              {(onboardingQuery.data?.steps ?? []).map((step, idx) => (
                <div
                  key={step.id}
                  className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    {step.done ? (
                      <CheckCircle2 className="h-4 w-4 text-[#16A34A]" aria-hidden="true" />
                    ) : (
                      <Circle className="h-4 w-4 text-[#CBD5E1]" aria-hidden="true" />
                    )}
                    <span className={step.done ? "font-medium text-[#0F172A]" : "text-[#475569]"}>
                      {idx + 1}. {step.label}
                    </span>
                  </div>
                  <Link to={step.route} className="font-medium text-[#2563EB] hover:underline">
                    Open →
                  </Link>
                </div>
              ))}
            </div>
          </Card>
        )}

        {tab === "policy" && (
          <Card>
            <SectionHeader
              title="Collection Policy & Guardrails"
              description="Control reminder tone, frequency caps, quiet hours, and mandatory approval gates."
            />
            <div className="space-y-4 p-5">
              {!isAdmin && (
                <InsightPanel tone="info" title="Read-only access">
                  Only Organization Owners and Admins can modify collection policies.
                </InsightPanel>
              )}
              {draft && (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    <Field label="Preferred Channel" htmlFor="pol-ch">
                      <Select
                        id="pol-ch"
                        disabled={!isAdmin}
                        value={draft.preferred_channel}
                        onChange={(e) => setDraft({ ...draft, preferred_channel: e.target.value })}
                      >
                        <option value="email">Email</option>
                        <option value="whatsapp">WhatsApp</option>
                        <option value="sms">SMS</option>
                      </Select>
                    </Field>
                    <Field label="Reminder Tone" htmlFor="pol-tone">
                      <Select
                        id="pol-tone"
                        disabled={!isAdmin}
                        value={draft.reminder_tone}
                        onChange={(e) => setDraft({ ...draft, reminder_tone: e.target.value })}
                      >
                        <option value="polite">Polite</option>
                        <option value="neutral">Neutral / Professional</option>
                        <option value="firm">Firm (Non-aggressive)</option>
                      </Select>
                    </Field>
                    <Field label="Max Reminders / Week" htmlFor="pol-max">
                      <Input
                        id="pol-max"
                        type="number"
                        min={0}
                        max={14}
                        disabled={!isAdmin}
                        value={draft.max_reminders_per_week}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            max_reminders_per_week: Number(e.target.value) || 0,
                          })
                        }
                      />
                    </Field>
                    <Field label="Quiet Hours Start (IST)" htmlFor="pol-qs">
                      <Input
                        id="pol-qs"
                        disabled={!isAdmin}
                        value={draft.quiet_hours_start}
                        onChange={(e) => setDraft({ ...draft, quiet_hours_start: e.target.value })}
                      />
                    </Field>
                    <Field label="Quiet Hours End (IST)" htmlFor="pol-qe">
                      <Input
                        id="pol-qe"
                        disabled={!isAdmin}
                        value={draft.quiet_hours_end}
                        onChange={(e) => setDraft({ ...draft, quiet_hours_end: e.target.value })}
                      />
                    </Field>
                    <Field label="Default Link Expiry (Hours)" htmlFor="pol-exp">
                      <Input
                        id="pol-exp"
                        type="number"
                        min={1}
                        max={720}
                        disabled={!isAdmin}
                        value={draft.default_link_expiry_hours}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            default_link_expiry_hours: Number(e.target.value) || 168,
                          })
                        }
                      />
                    </Field>
                  </div>
                  <div className="space-y-2 border-t border-[#E2E8F0] pt-4">
                    <label className="flex items-center gap-2 text-[#0F172A]">
                      <input
                        type="checkbox"
                        disabled={!isAdmin}
                        checked={draft.auto_pause_on_dispute}
                        onChange={(e) =>
                          setDraft({ ...draft, auto_pause_on_dispute: e.target.checked })
                        }
                        className="rounded border-[#CBD5E1] text-[#2563EB]"
                      />
                      Auto-pause reminders on invoices with an open blocking dispute
                    </label>
                    <label className="flex items-center gap-2 text-[#0F172A]">
                      <input
                        type="checkbox"
                        disabled={!isAdmin}
                        checked={draft.require_approval_for_all_actions}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            require_approval_for_all_actions: e.target.checked,
                          })
                        }
                        className="rounded border-[#CBD5E1] text-[#2563EB]"
                      />
                      Require explicit human approval before executing AI-proposed actions
                    </label>
                  </div>
                  {isAdmin && (
                    <div className="flex justify-end pt-2">
                      <Button
                        variant="primary"
                        size="md"
                        disabled={savePolicyMutation.isPending}
                        onClick={() => savePolicyMutation.mutate()}
                      >
                        {savePolicyMutation.isPending ? "Saving…" : "Save Policy"}
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </div>
          </Card>
        )}

        {tab === "automation" && (
          <Card>
            <SectionHeader
              title="Reminder rules & emergency pause"
              description="Redis/Celery workers halt strictly at manual-dispatch review after checking consent, disputes, promises, quiet hours, and caps."
            />
            <div className="space-y-4 p-5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-4">
                <div>
                  <p className="font-semibold text-[#0F172A]">
                    Emergency Pause Status:{" "}
                    {automationQuery.data?.paused ? "PAUSED" : "READY (Manual Dispatch Gate)"}
                  </p>
                  <p className="mt-1 text-[#64748B]">
                    {automationQuery.data?.pause_reason ?? automationQuery.data?.note}
                  </p>
                </div>
                <StatusBadge
                  status={automationQuery.data?.paused ? "warning" : "configured"}
                  label={automationQuery.data?.paused ? "Paused" : "Manual Gate"}
                />
              </div>
              {isAdmin && (
                <div className="flex flex-wrap items-end gap-3">
                  <div className="min-w-[220px] flex-1">
                    <Field label="Reason / Audit Note" htmlFor="pause-reason">
                      <Input
                        id="pause-reason"
                        value={pauseReason}
                        onChange={(e) => setPauseReason(e.target.value)}
                        placeholder="e.g. Festival holiday hold or billing audit"
                      />
                    </Field>
                  </div>
                  <Button
                    variant={automationQuery.data?.paused ? "primary" : "secondary"}
                    size="md"
                    disabled={togglePauseMutation.isPending}
                    onClick={() => togglePauseMutation.mutate(!automationQuery.data?.paused)}
                  >
                    <PauseCircle className="h-3.5 w-3.5" aria-hidden="true" />
                    {automationQuery.data?.paused ? "Lift Emergency Pause" : "Pause All Automation"}
                  </Button>
                </div>
              )}
            </div>
          </Card>
        )}

        {tab === "portal" && (
          <div className="space-y-4">
            <Card>
              <SectionHeader
                title="Issue Scoped Buyer Self-Service Link"
                description="Generates an expiring, revocable token granting one buyer access strictly to their own open invoices, payments, statement CSV, promises & disputes (zero AI risk scores exposed)."
              />
              <div className="space-y-3 p-5 text-xs">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <Field label="Customer" htmlFor="portal-cust">
                    <Select
                      id="portal-cust"
                      value={portalCustId}
                      onChange={(e) => setPortalCustId(e.target.value)}
                    >
                      <option value="">Select customer…</option>
                      {(customersQuery.data?.items ?? []).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.display_name}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field label="Expiry (Hours, max 168)" htmlFor="portal-hrs">
                    <Input
                      id="portal-hrs"
                      type="number"
                      min={1}
                      max={168}
                      value={portalHours}
                      onChange={(e) => setPortalHours(e.target.value)}
                    />
                  </Field>
                  <div className="flex items-end">
                    <Button
                      variant="primary"
                      size="md"
                      disabled={!canWrite || !portalCustId || issuePortalMutation.isPending}
                      onClick={() => issuePortalMutation.mutate()}
                    >
                      Generate Portal Link
                    </Button>
                  </div>
                </div>
                {issuedPortalPath && (
                  <InsightPanel tone="info" title="New Scoped Portal Link (Copy Now)">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <code className="break-all text-[11px]">
                        {window.location.origin}
                        {issuedPortalPath}
                      </code>
                      <Link
                        to={issuedPortalPath}
                        target="_blank"
                        className="inline-flex items-center gap-1 font-semibold underline"
                      >
                        Preview <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </Link>
                    </div>
                  </InsightPanel>
                )}
              </div>
            </Card>

            <Card>
              <SectionHeader
                title="Issued Portal Tokens (Audit History)"
                description="Raw tokens are never stored or redisplayed. Revoke compromised links instantly."
              />
              <TableShell>
                <table className="w-full min-w-[640px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Customer</th>
                      <th className="px-4 py-3">Issued</th>
                      <th className="px-4 py-3">Expires</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {(portalTokensQuery.data ?? []).map((tok) => (
                      <tr key={tok.jti}>
                        <td className="px-4 py-2.5 font-medium text-[#0F172A]">
                          {tok.customer_name}
                        </td>
                        <td className="px-4 py-2.5 text-[#64748B]">
                          {formatShortDate(tok.issued_at)}
                        </td>
                        <td className="px-4 py-2.5 text-[#64748B]">
                          {formatShortDate(tok.expires_at)}
                        </td>
                        <td className="px-4 py-2.5">
                          <StatusBadge
                            status={tok.status === "active" ? "active" : "cancelled"}
                            label={tok.status}
                          />
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          {canWrite && tok.status === "active" && (
                            <Button
                              variant="secondary"
                              disabled={revokePortalMutation.isPending}
                              onClick={() => revokePortalMutation.mutate(tok.jti)}
                            >
                              Revoke
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                    {(portalTokensQuery.data ?? []).length === 0 && (
                      <tr>
                        <td colSpan={5} className="px-4 py-6 text-center text-[#64748B]">
                          No buyer portal tokens issued yet.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </TableShell>
            </Card>
          </div>
        )}

        {tab === "integrations" && (
          <div className="space-y-4">
            <InsightPanel tone="info" title="Security Policy">
              API secrets, webhook signing keys, and payment credentials remain strictly on the
              backend environment and are never returned to the browser.
            </InsightPanel>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <Card className="p-5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                    <h3 className="font-heading text-sm font-bold text-[#0F172A]">
                      {simStatusQuery.data?.provider === "simulator"
                        ? "Payments (Demo Simulator & Razorpay)"
                        : "Razorpay Payment Links"}
                    </h3>
                  </div>
                  <StatusBadge
                    status={
                      simStatusQuery.data?.can_create_links
                        ? "connected"
                        : (rzpQuery.data?.status ?? "not_configured")
                    }
                    label={
                      simStatusQuery.data?.can_create_links
                        ? "Demo payments enabled"
                        : rzpQuery.data?.status_label
                    }
                  />
                </div>
                <p className="mt-2 text-xs text-[#475569]">
                  {simStatusQuery.data?.provider === "simulator"
                    ? simStatusQuery.data.message
                    : (rzpQuery.data?.message ?? "Checking backend environment configuration…")}
                </p>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#E2E8F0] pt-3 text-[11px] text-[#64748B]">
                  <span className="inline-flex items-center gap-1">
                    <Lock className="h-3 w-3 text-[#2563EB]" aria-hidden="true" />
                    Provider:{" "}
                    {simStatusQuery.data?.provider ?? rzpQuery.data?.provider ?? "razorpay"} · Mode:{" "}
                    {rzpQuery.data?.mode ?? "test"} · Razorpay key:{" "}
                    {rzpQuery.data?.key_id_masked || "—"}
                  </span>
                  <Link to="/recoveriq" className="font-semibold text-[#2563EB] hover:underline">
                    Manage payment links →
                  </Link>
                </div>
              </Card>

              <Card className="p-5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <PlugZap className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                    <h3 className="font-heading text-sm font-bold text-[#0F172A]">
                      Message assistant account
                    </h3>
                  </div>
                  <StatusBadge
                    status={
                      verifyAiResult?.status ??
                      aiQuery.data?.status ??
                      (aiQuery.data?.configured ? "configured_unverified" : "not_configured")
                    }
                  />
                </div>
                <p className="mt-2 text-xs text-[#475569]">
                  {verifyAiResult?.message ??
                    aiQuery.data?.message ??
                    "Checking configured LLM adapter…"}
                </p>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#E2E8F0] pt-3 text-[11px] text-[#64748B]">
                  <span>
                    Provider: {aiQuery.data?.provider ?? "none"}
                    {aiQuery.data?.model ? ` · Model: ${aiQuery.data.model}` : ""}
                  </span>
                  {isAdmin && aiQuery.data?.configured && (
                    <Button
                      variant="secondary"
                      disabled={verifyingAi}
                      onClick={() => verifyAiConnection()}
                    >
                      {verifyingAi ? "Checking…" : "Verify connection"}
                    </Button>
                  )}
                </div>
              </Card>

              <Card className="p-5">
                <h3 className="font-heading text-sm font-bold text-[#0F172A]">
                  Messaging Channels
                </h3>
                <div className="mt-3 space-y-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-[#475569]">WhatsApp Business Cloud API</span>
                    <StatusBadge status={integQuery.data?.whatsapp.status ?? "not_configured"} />
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[#475569]">Email (SMTP)</span>
                    <StatusBadge status={integQuery.data?.email.status ?? "not_configured"} />
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[#475569]">SMS Gateway</span>
                    <StatusBadge status={integQuery.data?.sms.status ?? "not_configured"} />
                  </div>
                </div>
              </Card>

              <Card className="p-5">
                <h3 className="font-heading text-sm font-bold text-[#0F172A]">
                  PDF &amp; document reading
                </h3>
                <div className="mt-3 space-y-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-[#475569]">Supported Formats</span>
                    <span className="font-mono text-[#0F172A]">
                      {(capsQuery.data?.supported_formats ?? [".csv", ".xlsx", ".pdf"]).join(", ")}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[#475569]">Scanned PDF OCR (Tesseract)</span>
                    <StatusBadge
                      status={capsQuery.data?.ocr_available ? "active" : "not_configured"}
                      label={capsQuery.data?.ocr_available ? "Available" : "Disabled"}
                    />
                  </div>
                </div>
              </Card>
            </div>

            {integQuery.data?.diagnostics && (
              <Card>
                <SectionHeader
                  title="System &amp; Integration Health"
                  description="Live checks are separated from unverified environment variables. No secrets or host URLs are exposed."
                />
                <TableShell>
                  <table className="w-full min-w-[600px] text-left text-xs">
                    <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                      <tr>
                        <th className="px-4 py-2.5">Component</th>
                        <th className="px-4 py-2.5">Status</th>
                        <th className="px-4 py-2.5">Details</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {(
                        [
                          ["PostgreSQL", integQuery.data.diagnostics.postgresql],
                          ["Redis", integQuery.data.diagnostics.redis],
                          ["Background worker (Celery)", integQuery.data.diagnostics.celery_worker],
                          ["Gemini AI provider", integQuery.data.diagnostics.gemini],
                          ["Payment risk model", integQuery.data.diagnostics.payment_risk_model],
                          ["Razorpay test mode", integQuery.data.diagnostics.razorpay_test_mode],
                          ["Razorpay webhooks", integQuery.data.diagnostics.razorpay_webhook],
                          ["WhatsApp", integQuery.data.diagnostics.whatsapp],
                          ["Email (SMTP)", integQuery.data.diagnostics.smtp],
                          ["SMS", integQuery.data.diagnostics.sms],
                          ["Scanned PDF OCR", integQuery.data.diagnostics.ocr],
                        ] as Array<[string, DiagnosticItem]>
                      ).map(([label, item]) => (
                        <tr key={label}>
                          <td className="px-4 py-2.5 font-medium text-[#0F172A]">{label}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge status={item?.status ?? "unverified"} />
                          </td>
                          <td className="px-4 py-2.5 text-[#475569]">
                            {item?.message ??
                              (item?.missing_requirements?.length
                                ? "Missing required account settings."
                                : "—")}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableShell>
              </Card>
            )}
          </div>
        )}

        {tab === "plan" && (
          <div className="space-y-4">
            <InsightPanel tone="warning" title="Billing Disabled — Unvalidated Pilot Hypotheses">
              {saasQuery.data?.disclaimer ??
                "Pricing tiers are unvalidated hypotheses only. No charges or subscriptions are active."}
            </InsightPanel>

            {saasQuery.data && (
              <>
                <section className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
                  {Object.entries(saasQuery.data.usage).map(([k, v]) => (
                    <KpiCard key={k} label={k.replace(/_/g, " ")} value={v} />
                  ))}
                </section>

                <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
                  {saasQuery.data.plan_hypotheses.map((plan) => (
                    <Card key={plan.tier} className="p-5 text-xs">
                      <p className="font-heading text-sm font-bold text-[#0F172A]">{plan.tier}</p>
                      <p className="tabular-nums mt-1 font-heading text-2xl font-extrabold text-[#2563EB]">
                        ₹{plan.price_inr_monthly.toLocaleString("en-IN")}
                        <span className="text-xs font-normal text-[#64748B]">/mo (hypothesis)</span>
                      </p>
                      <ul className="mt-3 space-y-1 text-[#475569]">
                        {plan.features.map((f) => (
                          <li key={f}>• {f}</li>
                        ))}
                      </ul>
                    </Card>
                  ))}
                </section>
              </>
            )}

            <Card>
              <SectionHeader
                title="Pilot Support & Feedback"
                description="Share issues or workflow feedback directly into the organization audit log."
              />
              <div className="space-y-3 p-5 text-xs">
                <Field label="Subject" htmlFor="sup-subj">
                  <Input
                    id="sup-subj"
                    value={supportSubject}
                    onChange={(e) => setSupportSubject(e.target.value)}
                    placeholder="e.g. Tally export mapping observation"
                  />
                </Field>
                <Field label="Details" htmlFor="sup-msg">
                  <Textarea
                    id="sup-msg"
                    rows={2}
                    value={supportMessage}
                    onChange={(e) => setSupportMessage(e.target.value)}
                    placeholder="Describe your feedback or issue…"
                  />
                </Field>
                <Button
                  variant="primary"
                  size="md"
                  disabled={
                    supportSubject.trim().length < 3 ||
                    supportMessage.trim().length < 5 ||
                    supportMutation.isPending
                  }
                  onClick={() => supportMutation.mutate()}
                >
                  Log Feedback
                </Button>
              </div>
            </Card>
          </div>
        )}
      </div>
    </WorkspaceLayout>
  );
}
