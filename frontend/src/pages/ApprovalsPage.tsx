import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CheckSquare, Edit3, X } from "lucide-react";
import { useState } from "react";
import { ConfirmDialog, Drawer, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Card,
  Field,
  Input,
  Tabs,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { FOLLOWUPS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import { formatShortDate } from "@/utils/format";

interface ApprovalItem {
  id: string;
  action_type: string;
  customer_name: string | null;
  invoice_number: string | null;
  explanation: string;
  ai_rationale: string | null;
  risk_level: string;
  status: string;
  payload_json: Record<string, unknown>;
  payload_sha256?: string;
  rejection_reason?: string | null;
  failure_reason?: string | null;
  execution_result?: Record<string, unknown> | null;
  created_at?: string;
  executed_at?: string | null;
}

export function ApprovalsPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [statusTab, setStatusTab] = useState<
    "all" | "pending" | "completed" | "rejected" | "failed"
  >("all");
  const [selected, setSelected] = useState<ApprovalItem | null>(null);
  const [rejectTarget, setRejectTarget] = useState<ApprovalItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [editTarget, setEditTarget] = useState<ApprovalItem | null>(null);
  const [editJson, setEditJson] = useState("");
  const [editExplanation, setEditExplanation] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const approvalsQuery = useQuery({
    queryKey: ["approvals"],
    queryFn: () => apiRequest<ApprovalItem[]>("/api/v1/approvals"),
  });

  function refreshAll() {
    queryClient.invalidateQueries({ queryKey: ["approvals"] });
    queryClient.invalidateQueries({ queryKey: ["promises"] });
    queryClient.invalidateQueries({ queryKey: ["disputes"] });
    queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    queryClient.invalidateQueries({ queryKey: ["collections-tasks"] });
  }

  const approveMutation = useMutation({
    mutationFn: (id: string) => apiRequest(`/api/v1/approvals/${id}/approve`, { method: "POST" }),
    onSuccess: () => {
      setErrMsg(null);
      setSelected(null);
      setFeedback("Proposal approved and executed with audit trail.");
      refreshAll();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Approval failed."),
  });

  const rejectMutation = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      apiRequest(`/api/v1/approvals/${id}/reject`, {
        method: "POST",
        body: JSON.stringify({
          reason: reason.trim() || "Declined during review",
        }),
      }),
    onSuccess: () => {
      setRejectTarget(null);
      setRejectReason("");
      setSelected(null);
      setFeedback("Proposal rejected.");
      refreshAll();
    },
    onError: (err) => {
      setRejectTarget(null);
      setErrMsg(err instanceof Error ? err.message : "Rejection failed.");
    },
  });

  const editMutation = useMutation({
    mutationFn: () => {
      if (!editTarget) throw new Error("No proposal selected.");
      const parsed = JSON.parse(editJson) as Record<string, unknown>;
      return apiRequest(`/api/v1/approvals/${editTarget.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          payload_json: parsed,
          explanation: editExplanation.trim() || undefined,
        }),
      });
    },
    onSuccess: () => {
      setEditTarget(null);
      setErrMsg(null);
      setFeedback("Proposal payload updated and SHA-256 hash refreshed.");
      refreshAll();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Invalid JSON payload."),
  });

  const items = approvalsQuery.data ?? [];
  const filtered = items.filter((item) => statusTab === "all" || item.status === statusTab);
  const pendingCount = items.filter((i) => i.status === "pending").length;

  return (
    <WorkspaceLayout
      title="Needs approval"
      subtitle="Review and approve suggested follow-ups, promises, issues, or reminders before anything happens"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Follow-ups", to: "/collections" },
        { label: "Needs approval" },
      ]}
    >
      <SectionSubNav ariaLabel="Follow-ups sections" items={FOLLOWUPS_SUBNAV} />
      <div className="space-y-4">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {errMsg && <ErrorBanner message={errMsg} />}

        <Tabs
          ariaLabel="Filter approvals"
          value={statusTab}
          onChange={setStatusTab}
          tabs={[
            { id: "all", label: "All", count: items.length },
            { id: "pending", label: "Pending", count: pendingCount },
            { id: "completed", label: "Completed" },
            { id: "rejected", label: "Rejected" },
            { id: "failed", label: "Failed" },
          ]}
        />

        {approvalsQuery.isLoading && <SkeletonTable rows={4} cols={4} />}
        {approvalsQuery.isError && (
          <ErrorBanner
            message="Failed to load approval queue."
            onRetry={() => approvalsQuery.refetch()}
          />
        )}
        {!approvalsQuery.isLoading && !approvalsQuery.isError && filtered.length === 0 && (
          <EmptyState
            icon={<CheckSquare className="h-5 w-5" aria-hidden="true" />}
            title="No approvals in this view"
            description="Suggested payment promises, payment issues, tasks, payment links, or reminders always wait here for your approval."
          />
        )}
        <div className="space-y-3">
          {filtered.map((item) => (
            <Card key={item.id} className="p-5">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSelected(item)}
                      className="font-heading text-sm font-bold text-[#0F172A] capitalize hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                    >
                      {item.action_type.replace(/_/g, " ")}
                    </button>
                    <StatusBadge status={item.status} />
                    <StatusBadge status={item.risk_level} label={`Risk: ${item.risk_level}`} />
                  </div>
                  <p className="mt-1.5 text-xs text-[#0F172A]">{item.explanation}</p>
                  <p className="mt-0.5 text-[11px] text-[#64748B]">
                    {item.customer_name ?? "Organization-level"}
                    {item.invoice_number ? ` · ${item.invoice_number}` : ""}
                    {item.created_at ? ` · ${formatShortDate(item.created_at)}` : ""}
                  </p>
                  {item.ai_rationale && (
                    <p className="mt-2 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-[11px] text-[#475569]">
                      <strong>Rationale:</strong> {item.ai_rationale}
                    </p>
                  )}
                  {item.failure_reason && (
                    <p className="mt-2 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-3 py-1.5 text-[11px] text-[#991B1B]">
                      <strong>Failure:</strong> {item.failure_reason}
                    </p>
                  )}
                  {item.rejection_reason && (
                    <p className="mt-2 text-[11px] text-[#64748B]">
                      Rejection reason: {item.rejection_reason}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="secondary" size="sm" onClick={() => setSelected(item)}>
                    Inspect
                  </Button>
                  {canWrite && item.status === "pending" && (
                    <>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          setEditTarget(item);
                          setEditJson(JSON.stringify(item.payload_json, null, 2));
                          setEditExplanation(item.explanation);
                        }}
                      >
                        <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                        Edit
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        className="hover:border-[#FECACA] hover:bg-[#FEF2F2] hover:text-[#DC2626]"
                        onClick={() => {
                          setRejectTarget(item);
                          setRejectReason("");
                        }}
                      >
                        <X className="h-3.5 w-3.5" aria-hidden="true" />
                        Reject
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={approveMutation.isPending}
                        onClick={() => approveMutation.mutate(item.id)}
                      >
                        <Check className="h-3.5 w-3.5" aria-hidden="true" />
                        Approve & Execute
                      </Button>
                    </>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      </div>

      {/* Proposal Detail Drawer */}
      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected ? selected.action_type.replace(/_/g, " ") : "Proposal Details"}
        subtitle={selected?.customer_name ?? "Organization-level"}
        widthClass="max-w-lg"
      >
        {selected && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={selected.status} />
              <StatusBadge status={selected.risk_level} label={`Risk: ${selected.risk_level}`} />
            </div>
            <p className="text-[#0F172A]">{selected.explanation}</p>
            {selected.payload_sha256 && (
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                <p className="text-[10px] font-semibold text-[#64748B] uppercase">
                  Payload Integrity Hash (SHA-256)
                </p>
                <p className="mt-1 break-all font-mono text-[10px] text-[#475569]">
                  {selected.payload_sha256}
                </p>
              </div>
            )}
            <div>
              <p className="mb-1.5 text-[10px] font-semibold text-[#64748B] uppercase">
                Exact Action Payload
              </p>
              <pre className="overflow-x-auto rounded-md border border-[#E2E8F0] bg-[#0F172A] p-3 text-[11px] text-[#E2E8F0]">
                {JSON.stringify(selected.payload_json, null, 2)}
              </pre>
            </div>
            {selected.execution_result && (
              <div>
                <p className="mb-1.5 text-[10px] font-semibold text-[#64748B] uppercase">
                  Execution Result
                </p>
                <pre className="overflow-x-auto rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-[11px] text-[#0F172A]">
                  {JSON.stringify(selected.execution_result, null, 2)}
                </pre>
              </div>
            )}
          </div>
        )}
      </Drawer>

      {/* Edit Pending Payload Modal */}
      <Modal
        open={Boolean(editTarget)}
        onClose={() => setEditTarget(null)}
        title="Edit Pending Proposal"
        subtitle="Editing updates the payload SHA-256 hash prior to approval."
      >
        <div className="space-y-3">
          <Field label="Explanation" htmlFor="appr-exp">
            <Input
              id="appr-exp"
              value={editExplanation}
              onChange={(e) => setEditExplanation(e.target.value)}
            />
          </Field>
          <Field label="Payload JSON" htmlFor="appr-json">
            <Textarea
              id="appr-json"
              rows={8}
              className="font-mono text-xs"
              value={editJson}
              onChange={(e) => setEditJson(e.target.value)}
            />
          </Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setEditTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={editMutation.isPending}
              onClick={() => editMutation.mutate()}
            >
              {editMutation.isPending ? "Saving…" : "Save Changes"}
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(rejectTarget)}
        onClose={() => setRejectTarget(null)}
        onConfirm={() => {
          if (rejectTarget) rejectMutation.mutate({ id: rejectTarget.id, reason: rejectReason });
        }}
        title="Reject Proposal"
        description="Rejecting logs the decision permanently in the audit trail and prevents execution."
        confirmLabel="Confirm Rejection"
        isPending={rejectMutation.isPending}
      >
        <Field label="Rejection Reason" htmlFor="appr-rej-reason" required>
          <Input
            id="appr-rej-reason"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Incorrect amount / awaiting buyer call"
          />
        </Field>
      </ConfirmDialog>
    </WorkspaceLayout>
  );
}
