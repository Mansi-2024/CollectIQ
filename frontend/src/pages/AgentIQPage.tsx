import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, MessageSquarePlus, Send, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Modal } from "@/components/ui/Overlay";
import {
  Button,
  Card,
  Field,
  InsightPanel,
  SectionHeader,
  Select,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { FOLLOWUPS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, PaginatedResponse } from "@/types/api";
import { formatShortDate } from "@/utils/format";

interface AIStatus {
  configured: boolean;
  provider: string;
  model: string | null;
  message: string;
  registered_tools: Array<{ name: string; permission_level: string; description: string }>;
}

interface ConvMessage {
  id: string;
  direction?: string;
  sender_name: string | null;
  raw_text: string;
  message_timestamp?: string | null;
  language: string | null;
  ai_analysis_status: string;
  ai_provider?: string | null;
  extraction_json: Record<string, unknown> | null;
}

interface ConvThread {
  id: string;
  channel: string;
  title: string;
  customer_id: string | null;
  created_at?: string;
  messages: ConvMessage[];
}

interface AskResponse {
  ai_status: string;
  provider?: string;
  model?: string;
  answer: string | null;
  message?: string;
}

export function AgentIQPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [selectedConvId, setSelectedConvId] = useState<string | null>(null);
  const [selectedMsgId, setSelectedMsgId] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [rawText, setRawText] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [isWaExport, setIsWaExport] = useState(false);
  const [question, setQuestion] = useState("");
  const [askResult, setAskResult] = useState<AskResponse | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const statusQuery = useQuery({
    queryKey: ["agentiq-status"],
    queryFn: () => apiRequest<AIStatus>("/api/v1/agentiq/status"),
  });

  const convsQuery = useQuery({
    queryKey: ["agentiq-conversations"],
    queryFn: () => apiRequest<ConvThread[]>("/api/v1/agentiq/conversations"),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
  });

  const ingestMutation = useMutation({
    mutationFn: () =>
      apiRequest<{ conversation_id: string; messages_created: number }>(
        "/api/v1/agentiq/conversations",
        {
          method: "POST",
          body: JSON.stringify({
            customer_id: customerId || undefined,
            channel: isWaExport ? "whatsapp_export" : "manual_note",
            raw_text: rawText,
            is_whatsapp_export: isWaExport,
          }),
        },
      ),
    onSuccess: (res) => {
      setRawText("");
      setCustomerId("");
      setIsWaExport(false);
      setShowImport(false);
      setErrMsg(null);
      setSelectedConvId(res.conversation_id);
      setFeedback(`Stored ${res.messages_created} message(s) verbatim for review.`);
      queryClient.invalidateQueries({ queryKey: ["agentiq-conversations"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to save message."),
  });

  const analyzeMutation = useMutation({
    mutationFn: (payload: { messageId: string; customerId: string | null }) =>
      apiRequest<{ ai_status: string; message?: string; queued_approvals?: string[] }>(
        `/api/v1/agentiq/messages/${payload.messageId}/analyze`,
        {
          method: "POST",
          body: JSON.stringify({ customer_id: payload.customerId || undefined }),
        },
      ),
    onSuccess: (res, vars) => {
      setSelectedMsgId(vars.messageId);
      setErrMsg(null);
      queryClient.invalidateQueries({ queryKey: ["agentiq-conversations"] });
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
      if (res.ai_status === "disconnected") {
        setFeedback(res.message ?? "Connect your account in Settings to analyse messages.");
      } else {
        setFeedback(
          `Message reviewed. Added ${res.queued_approvals?.length ?? 0} item(s) to Needs approval.`,
        );
      }
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Analysis failed."),
  });

  const askMutation = useMutation({
    mutationFn: () =>
      apiRequest<AskResponse>("/api/v1/agentiq/ask", {
        method: "POST",
        body: JSON.stringify({
          question: question.trim(),
          customer_id: activeConv?.customer_id || undefined,
        }),
      }),
    onSuccess: (res) => {
      setAskResult(res);
      setErrMsg(null);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Agent query failed."),
  });

  const status = statusQuery.data;
  const threads = convsQuery.data ?? [];
  const activeConv = threads.find((t) => t.id === selectedConvId) ?? threads[0] ?? null;
  const activeMsg =
    activeConv?.messages.find((m) => m.id === selectedMsgId) ??
    activeConv?.messages[activeConv.messages.length - 1] ??
    null;

  const extraction = activeMsg?.extraction_json as
    | {
        language?: string;
        normalized_text?: string;
        intents?: Array<{ intent?: string; confidence?: number; evidence_span?: string }>;
        promises?: Array<{
          amount?: string | number | null;
          raw_date_phrase?: string | null;
          resolved_date?: string | null;
          is_conditional?: boolean;
          confidence?: number;
          calculated_balance_note?: string | null;
          amount_source?: string;
        }>;
        disputes?: Array<{
          category?: string;
          explanation?: string;
          disputed_amount?: string | number | null;
        }>;
        uncertainty_notes?: string[];
        recommended_next_action?: string;
      }
    | null
    | undefined;

  return (
    <WorkspaceLayout
      title="Customer messages"
      subtitle="Paste WhatsApp, SMS, or email replies in English, Hindi, Marathi, or Hinglish to spot payment promises and issues"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Follow-ups", to: "/collections" },
        { label: "Customer messages" },
      ]}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/approvals"
            className="rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC]"
          >
            Needs approval
          </Link>
          {canWrite && (
            <Button variant="primary" size="md" onClick={() => setShowImport(true)}>
              <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
              Paste message
            </Button>
          )}
        </div>
      }
    >
      <SectionSubNav ariaLabel="Follow-ups sections" items={FOLLOWUPS_SUBNAV} />
      <div className="space-y-5">
        {status && (
          <InsightPanel
            tone={status.configured ? "info" : "warning"}
            title={
              status.configured
                ? `Message assistant connected (${status.provider}${status.model ? ` · ${status.model}` : ""})`
                : "Connect your account to analyse messages"
            }
          >
            {status.message} Messages are stored safely verbatim and every suggested action waits
            for your approval.
          </InsightPanel>
        )}

        {errMsg && <ErrorBanner message={errMsg} />}
        {feedback && (
          <ToastBanner tone="info" message={feedback} onDismiss={() => setFeedback(null)} />
        )}

        {convsQuery.isLoading && <SkeletonTable rows={5} cols={3} />}
        {convsQuery.isError && (
          <ErrorBanner
            message="Failed to load conversations."
            onRetry={() => convsQuery.refetch()}
          />
        )}

        {!convsQuery.isLoading && !convsQuery.isError && threads.length === 0 && (
          <EmptyState
            icon={<Bot className="h-5 w-5" aria-hidden="true" />}
            title="No conversations imported yet"
            description="Paste WhatsApp, SMS, email, or call notes to preserve original customer text and inspect structured interpretations."
            action={
              canWrite ? (
                <Button variant="primary" size="md" onClick={() => setShowImport(true)}>
                  Import First Conversation
                </Button>
              ) : undefined
            }
          />
        )}

        {threads.length > 0 && (
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
            {/* Left Pane: Thread List */}
            <Card className="lg:col-span-3">
              <SectionHeader title={`Threads (${threads.length})`} />
              <div className="divide-y divide-[#E2E8F0]">
                {threads.map((t) => {
                  const active = t.id === activeConv?.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => {
                        setSelectedConvId(t.id);
                        setSelectedMsgId(null);
                      }}
                      className={`block w-full px-4 py-3 text-left text-xs transition-colors ${
                        active ? "bg-[#EFF6FF]" : "hover:bg-[#F8FAFC]"
                      }`}
                    >
                      <p
                        className={`truncate font-semibold ${active ? "text-[#2563EB]" : "text-[#0F172A]"}`}
                      >
                        {t.title}
                      </p>
                      <div className="mt-1 flex items-center justify-between text-[10px] text-[#64748B]">
                        <span className="uppercase">{t.channel.replace(/_/g, " ")}</span>
                        <span>{t.messages.length} msg</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </Card>

            {/* Center Pane: Message Thread */}
            <Card className="lg:col-span-5">
              <SectionHeader
                title={activeConv?.title ?? "Conversation"}
                description={
                  activeConv?.created_at
                    ? `Channel: ${activeConv.channel.replace(/_/g, " ")} · ${formatShortDate(activeConv.created_at)}`
                    : undefined
                }
              />
              <div className="space-y-3 p-4">
                {(activeConv?.messages ?? []).map((m) => {
                  const selected = m.id === activeMsg?.id;
                  return (
                    <div
                      key={m.id}
                      onClick={() => setSelectedMsgId(m.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") setSelectedMsgId(m.id);
                      }}
                      className={`rounded-md border p-3.5 text-xs transition-colors focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none ${
                        selected
                          ? "border-[#2563EB] bg-[#EFF6FF]/40"
                          : "border-[#E2E8F0] bg-[#F8FAFC] hover:border-[#CBD5E1]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-[#0F172A]">
                          {m.sender_name || "Customer Message"}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {m.language && (
                            <span className="rounded border border-[#E2E8F0] bg-white px-1.5 py-0.5 text-[10px] text-[#475569] uppercase">
                              {m.language}
                            </span>
                          )}
                          <StatusBadge status={m.ai_analysis_status} />
                        </div>
                      </div>
                      <p className="mt-2 whitespace-pre-wrap leading-relaxed text-[#111827]">
                        {m.raw_text}
                      </p>
                      <div className="mt-2.5 flex items-center justify-between">
                        <span className="text-[10px] text-[#64748B]">
                          {m.message_timestamp
                            ? formatShortDate(m.message_timestamp)
                            : "Verbatim text"}
                        </span>
                        {canWrite && (
                          <Button
                            variant="secondary"
                            size="sm"
                            disabled={analyzeMutation.isPending}
                            onClick={(e) => {
                              e.stopPropagation();
                              analyzeMutation.mutate({
                                messageId: m.id,
                                customerId: activeConv?.customer_id ?? null,
                              });
                            }}
                          >
                            <Bot className="h-3 w-3 text-[#2563EB]" aria-hidden="true" />
                            Analyse message
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>

            {/* Right Pane: Message Details Inspector */}
            <Card className="lg:col-span-4">
              <SectionHeader
                title="What we understood"
                description="Explicit promises, payment issues, and suggested next steps"
              />
              <div className="space-y-4 p-4 text-xs">
                {!extraction ? (
                  <p className="py-6 text-center text-[#64748B]">
                    Select a reviewed message or click <strong>Analyse message</strong> to check for
                    payment promises and payment issues.
                  </p>
                ) : (
                  <>
                    {extraction.normalized_text && (
                      <div>
                        <p className="text-[10px] font-semibold text-[#64748B] uppercase">
                          Plain-language summary
                        </p>
                        <p className="mt-1 rounded bg-[#F8FAFC] p-2.5 text-[#0F172A]">
                          {extraction.normalized_text}
                        </p>
                      </div>
                    )}

                    {Array.isArray(extraction.intents) && extraction.intents.length > 0 && (
                      <div>
                        <p className="mb-1.5 text-[10px] font-semibold text-[#64748B] uppercase">
                          What the customer mentioned
                        </p>
                        <div className="space-y-1.5">
                          {extraction.intents.map((it, i) => (
                            <div key={i} className="rounded border border-[#E2E8F0] px-2.5 py-2">
                              <div className="flex items-center justify-between">
                                <span className="font-semibold text-[#0F172A] capitalize">
                                  {String(it.intent ?? "unknown").replace(/_/g, " ")}
                                </span>
                                {typeof it.confidence === "number" && (
                                  <span className="tabular-nums text-[10px] text-[#64748B]">
                                    {Math.round(it.confidence * 100)}% conf.
                                  </span>
                                )}
                              </div>
                              {it.evidence_span && (
                                <p className="mt-0.5 italic text-[#475569]">
                                  &ldquo;{it.evidence_span}&rdquo;
                                </p>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {Array.isArray(extraction.promises) && extraction.promises.length > 0 && (
                      <div>
                        <p className="mb-1.5 text-[10px] font-semibold text-[#64748B] uppercase">
                          Explicit payment promises
                        </p>
                        {extraction.promises.map((p, i) => (
                          <div
                            key={i}
                            className="mb-1.5 rounded border border-[#BFDBFE] bg-[#EFF6FF] p-2.5 text-[#1E3A8A]"
                          >
                            <p className="font-semibold">
                              Explicit amount: {p.amount ?? "Not stated"} · Date:{" "}
                              {p.resolved_date ?? p.raw_date_phrase ?? "Needs confirmation"}
                            </p>
                            {typeof p.calculated_balance_note === "string" &&
                              p.calculated_balance_note && (
                                <p className="mt-1 text-[11px] text-[#475569]">
                                  {p.calculated_balance_note}
                                </p>
                              )}
                            {p.is_conditional && (
                              <p className="mt-0.5 text-[11px] text-[#B45309]">
                                Conditional / needs your review
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {Array.isArray(extraction.disputes) && extraction.disputes.length > 0 && (
                      <div>
                        <p className="mb-1.5 text-[10px] font-semibold text-[#64748B] uppercase">
                          Reported payment issues
                        </p>
                        {extraction.disputes.map((d, i) => (
                          <div
                            key={i}
                            className="rounded border border-[#FECACA] bg-[#FEF2F2] p-2.5 text-[#991B1B]"
                          >
                            <p className="font-semibold capitalize">
                              {String(d.category ?? "dispute").replace(/_/g, " ")}
                            </p>
                            <p className="mt-0.5">{d.explanation}</p>
                          </div>
                        ))}
                      </div>
                    )}

                    {Array.isArray(extraction.uncertainty_notes) &&
                      extraction.uncertainty_notes.length > 0 && (
                        <div className="rounded border border-[#FDE68A] bg-[#FFFBEB] p-2.5 text-[#92400E]">
                          <p className="font-semibold">Needs clarification</p>
                          <ul className="mt-1 list-disc pl-4">
                            {extraction.uncertainty_notes.map((n, i) => (
                              <li key={i}>{n}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                    {extraction.recommended_next_action && (
                      <div className="border-t border-[#E2E8F0] pt-3">
                        <p className="text-[10px] font-semibold text-[#64748B] uppercase">
                          Proposed Next Step
                        </p>
                        <p className="mt-1 text-[#0F172A]">{extraction.recommended_next_action}</p>
                        <Link
                          to="/approvals"
                          className="mt-1.5 inline-block font-semibold text-[#2563EB] hover:underline"
                        >
                          Review in Needs approval →
                        </Link>
                      </div>
                    )}
                  </>
                )}
              </div>
            </Card>
          </div>
        )}

        {/* Quick Question Bar */}
        <Card>
          <SectionHeader
            title="Ask about your receivables"
            description="Ask a question using your live workspace data. Connect your account in Settings to enable answers."
          />
          <div className="p-4">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (question.trim().length >= 2) askMutation.mutate();
              }}
              className="flex flex-col gap-2 sm:flex-row"
            >
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="e.g. Which overdue invoices need attention today?"
                aria-label="Ask about your receivables"
                className="flex-1 rounded-md border border-[#E2E8F0] px-3 py-2 text-xs text-[#0F172A] placeholder-[#94A3B8] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/15 focus:outline-none"
              />
              <Button
                variant="primary"
                size="md"
                type="submit"
                disabled={question.trim().length < 2 || askMutation.isPending}
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                {askMutation.isPending ? "Checking…" : "Ask"}
              </Button>
            </form>
            {askResult && (
              <div className="mt-3 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 text-xs">
                {askResult.answer ? (
                  <p className="whitespace-pre-wrap text-[#0F172A]">{askResult.answer}</p>
                ) : (
                  <p className="text-[#92400E]">{askResult.message}</p>
                )}
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Import Conversation Modal */}
      <Modal
        open={showImport}
        onClose={() => setShowImport(false)}
        title="Import Customer Conversation"
        subtitle="Preserve raw English, Hindi, Marathi, or Hinglish text for review."
      >
        <div className="space-y-3">
          <Field label="Link Customer (Optional)" htmlFor="agent-cust">
            <Select
              id="agent-cust"
              value={customerId}
              onChange={(e) => setCustomerId(e.target.value)}
            >
              <option value="">Select customer…</option>
              {(customersQuery.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.display_name}
                </option>
              ))}
            </Select>
          </Field>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[#0F172A]">
            <input
              type="checkbox"
              checked={isWaExport}
              onChange={(e) => setIsWaExport(e.target.checked)}
              className="rounded border-[#CBD5E1] text-[#2563EB]"
            />
            Parse as WhatsApp `.txt` export format
          </label>
          <Field label="Message / Thread Text" htmlFor="agent-text" required>
            <Textarea
              id="agent-text"
              rows={5}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              placeholder="e.g. Bhai 50k Friday tak transfer kar dunga, thoda quantity issue hai bill me."
            />
          </Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setShowImport(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={!rawText.trim() || ingestMutation.isPending}
              onClick={() => ingestMutation.mutate()}
            >
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              {ingestMutation.isPending ? "Saving…" : "Save Conversation"}
            </Button>
          </div>
        </div>
      </Modal>
    </WorkspaceLayout>
  );
}
