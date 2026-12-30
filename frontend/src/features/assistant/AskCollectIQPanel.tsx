import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  History,
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  Plus,
  Send,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Button, ToastBanner } from "@/components/ui/Primitives";
import { useAuth } from "@/features/auth/AuthContext";
import { apiRequest } from "@/services/api";

interface AssistantStatus {
  ai_configured: boolean;
  ai_status: string;
  deterministic_tools_available: boolean;
  tool_count: number;
  suggested_prompts: string[];
}

interface AssistantActionProposal {
  id: string;
  action_type: string;
  preview_title: string;
  preview_summary: string;
  status: string;
}

interface AssistantMessageDto {
  id: string;
  role: "user" | "assistant";
  content: string;
  response_type: string;
  provider_name: string;
  data_as_of: string | null;
  structured: {
    metrics?: Array<{ label: string; value: string }>;
    tables?: Array<{ title: string; columns: string[]; rows: string[][] }>;
    sources?: Array<{ label: string; route: string }>;
    suggested_actions?: AssistantActionProposal[];
    warnings?: string[];
  } | null;
}

interface ConvSummary {
  id: string;
  title: string;
  last_message_at: string;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  onresult: ((ev: { results: ArrayLike<{ 0: { transcript: string } }> }) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
}

function renderInlineText(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
      <strong key={idx} className="font-semibold">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <span key={idx}>{part}</span>
    ),
  );
}

export default function AskCollectIQPanel({ onClose }: { onClose: () => void }) {
  const { organization } = useAuth();
  const orgId = organization?.id ?? "none";
  const location = useLocation();
  const queryClient = useQueryClient();
  const endRef = useRef<HTMLDivElement | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  const [convId, setConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AssistantMessageDto[]>([]);
  const [inputText, setInputText] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [listening, setListening] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  // Clear private conversation state whenever organization changes!
  useEffect(() => {
    setConvId(null);
    setMessages([]);
    setInputText("");
    setShowHistory(false);
    setErrMsg(null);
    setFeedback(null);
  }, [orgId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const statusQuery = useQuery({
    queryKey: ["assistant-status", orgId, location.pathname],
    queryFn: () =>
      apiRequest<AssistantStatus>(
        `/api/v1/assistant/status?route=${encodeURIComponent(location.pathname)}`,
      ),
  });

  const convsQuery = useQuery({
    queryKey: ["assistant-convs", orgId],
    queryFn: () => apiRequest<ConvSummary[]>("/api/v1/assistant/conversations?limit=15"),
    enabled: showHistory,
  });

  async function ensureConversation(): Promise<string> {
    if (convId) return convId;
    const created = await apiRequest<{ id: string }>("/api/v1/assistant/conversations", {
      method: "POST",
      body: JSON.stringify({ current_route: location.pathname }),
    });
    setConvId(created.id);
    return created.id;
  }

  const sendMutation = useMutation({
    mutationFn: async (text: string) => {
      const id = await ensureConversation();
      const tempId = `u-${Date.now()}`;
      setMessages((prev) => [
        ...prev,
        {
          id: tempId,
          role: "user",
          content: text,
          response_type: "text",
          provider_name: "user",
          data_as_of: null,
          structured: null,
        },
      ]);
      try {
        return await apiRequest<AssistantMessageDto>(
          `/api/v1/assistant/conversations/${id}/messages`,
          {
            method: "POST",
            body: JSON.stringify({ content: text, current_route: location.pathname }),
          },
        );
      } catch (err) {
        setMessages((prev) => prev.filter((m) => m.id !== tempId));
        setInputText(text);
        throw err;
      }
    },
    onSuccess: (reply) => {
      setMessages((prev) => [...prev, reply]);
      setErrMsg(null);
      queryClient.invalidateQueries({ queryKey: ["assistant-convs", orgId] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not send message."),
  });

  const confirmActionMutation = useMutation({
    mutationFn: (proposalId: string) =>
      apiRequest<{ status: string }>(`/api/v1/assistant/actions/${proposalId}/confirm`, {
        method: "POST",
      }),
    onSuccess: (_, proposalId) => {
      setFeedback("Action confirmed and created.");
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          structured: m.structured
            ? {
                ...m.structured,
                suggested_actions: (m.structured.suggested_actions ?? []).map((a) =>
                  a.id === proposalId ? { ...a, status: "confirmed" } : a,
                ),
              }
            : null,
        })),
      );
      queryClient.invalidateQueries({ queryKey: ["planner-goals"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Confirmation failed."),
  });

  const cancelActionMutation = useMutation({
    mutationFn: (proposalId: string) =>
      apiRequest<{ status: string }>(`/api/v1/assistant/actions/${proposalId}/cancel`, {
        method: "POST",
      }),
    onSuccess: (_, proposalId) => {
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          structured: m.structured
            ? {
                ...m.structured,
                suggested_actions: (m.structured.suggested_actions ?? []).map((a) =>
                  a.id === proposalId ? { ...a, status: "cancelled" } : a,
                ),
              }
            : null,
        })),
      );
    },
  });

  async function loadConversation(id: string) {
    try {
      const det = await apiRequest<{ messages: AssistantMessageDto[] }>(
        `/api/v1/assistant/conversations/${id}`,
      );
      setConvId(id);
      setMessages(det.messages);
      setShowHistory(false);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Could not load conversation.");
    }
  }

  async function deleteConversation(id: string) {
    try {
      await apiRequest(`/api/v1/assistant/conversations/${id}`, { method: "DELETE" });
      if (convId === id) {
        setConvId(null);
        setMessages([]);
      }
      queryClient.invalidateQueries({ queryKey: ["assistant-convs", orgId] });
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Could not delete conversation.");
    }
  }

  function handleSend(text?: string) {
    const val = (text ?? inputText).trim();
    if (!val || sendMutation.isPending) return;
    setInputText("");
    sendMutation.mutate(val);
  }

  function toggleVoice() {
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const Rec = w.SpeechRecognition ?? w.webkitSpeechRecognition;
    if (!Rec) {
      setErrMsg("Voice input is not supported in this browser. Type your message instead.");
      return;
    }
    const rec = new Rec();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.onresult = (ev) => {
      const transcript = ev.results?.[0]?.[0]?.transcript ?? "";
      if (transcript) setInputText((prev) => (prev ? `${prev} ${transcript}` : transcript));
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  }

  const prompts = statusQuery.data?.suggested_prompts ?? [];

  return (
    <div
      role="dialog"
      aria-label="Ask CollectIQ"
      className={`fixed inset-0 z-50 flex flex-col bg-white transition-[width] duration-200 sm:inset-auto sm:right-6 sm:bottom-20 sm:h-[640px] sm:max-h-[calc(100vh-120px)] sm:rounded-xl sm:border sm:border-[#E2E8F0] sm:shadow-xl ${
        expanded ? "sm:w-[560px]" : "sm:w-[428px]"
      }`}
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[#E2E8F0] bg-white px-4 py-3 sm:rounded-t-xl">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-[#2563EB] text-white">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
          </div>
          <div>
            <p className="font-heading text-sm font-bold text-[#0F172A]">Ask CollectIQ</p>
            <p className="text-[11px] text-[#64748B]">
              {statusQuery.data?.ai_configured
                ? "AI-assisted · Verified records"
                : "Calculated from your records"}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            title={expanded ? "Compact view" : "Expand view"}
            aria-label={expanded ? "Compact view" : "Expand view"}
            onClick={() => setExpanded((v) => !v)}
            className="hidden rounded p-1.5 text-[#64748B] hover:bg-[#F8FAFC] hover:text-[#0F172A] sm:inline-flex"
          >
            {expanded ? (
              <Minimize2 className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Maximize2 className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
          <button
            type="button"
            title="New conversation"
            aria-label="New conversation"
            onClick={() => {
              setConvId(null);
              setMessages([]);
              setShowHistory(false);
            }}
            className="rounded p-1.5 text-[#64748B] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            title="Conversation history"
            aria-label="Conversation history"
            onClick={() => setShowHistory((v) => !v)}
            className="rounded p-1.5 text-[#64748B] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
          >
            <History className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            title="Close"
            aria-label="Close Ask CollectIQ"
            onClick={onClose}
            className="rounded p-1.5 text-[#64748B] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 space-y-3 overflow-y-auto bg-[#F8FAFC] p-4 text-xs">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {errMsg && (
          <div className="rounded border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-[#991B1B]">
            {errMsg}
          </div>
        )}

        {showHistory ? (
          <div className="space-y-2">
            <p className="font-semibold text-[#0F172A]">Recent conversations</p>
            {(convsQuery.data ?? []).length === 0 ? (
              <p className="text-[#64748B]">No saved conversations yet.</p>
            ) : (
              (convsQuery.data ?? []).map((c) => (
                <div
                  key={c.id}
                  className="flex items-center justify-between gap-2 rounded-md border border-[#E2E8F0] bg-white px-3 py-2"
                >
                  <button
                    type="button"
                    onClick={() => loadConversation(c.id)}
                    className="min-w-0 flex-1 truncate text-left font-medium text-[#0F172A] hover:text-[#2563EB]"
                  >
                    {c.title}
                  </button>
                  <button
                    type="button"
                    aria-label="Delete conversation"
                    onClick={() => deleteConversation(c.id)}
                    className="text-[#94A3B8] hover:text-[#DC2626]"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              ))
            )}
          </div>
        ) : messages.length === 0 ? (
          <div className="space-y-3 py-4">
            <p className="font-heading text-sm font-bold text-[#0F172A]">
              How can I help with your business today?
            </p>
            <p className="text-[#64748B]">
              Ask in English, Hindi, Hinglish, or Marathi. Every number comes directly from your
              workspace ledger.
            </p>
            <div className="flex flex-col gap-2 pt-1">
              {prompts.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => handleSend(p)}
                  className="rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-left text-xs font-medium text-[#0F172A] transition-colors hover:border-[#2563EB] hover:bg-[#EFF6FF] hover:text-[#1D4ED8]"
                >
                  {p}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m) => (
            <div
              key={m.id}
              className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
            >
              <div
                className={`max-w-[92%] space-y-2 rounded-lg px-3 py-2.5 ${
                  m.role === "user"
                    ? "bg-[#2563EB] text-white"
                    : "border border-[#E2E8F0] bg-white text-[#0F172A]"
                }`}
              >
                <p className="whitespace-pre-wrap leading-relaxed">
                  {m.role === "assistant" ? renderInlineText(m.content) : m.content}
                </p>

                {m.structured?.metrics && m.structured.metrics.length > 0 && (
                  <div className="grid grid-cols-2 gap-2 pt-1">
                    {m.structured.metrics.map((mt) => (
                      <div
                        key={mt.label}
                        className="rounded border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-1.5"
                      >
                        <p className="text-[10px] text-[#64748B]">{mt.label}</p>
                        <p className="tabular-nums font-bold text-[#0F172A]">{mt.value}</p>
                      </div>
                    ))}
                  </div>
                )}

                {m.structured?.tables?.map((tb) => (
                  <div key={tb.title} className="overflow-x-auto pt-1">
                    <p className="mb-1 text-[10px] font-semibold text-[#64748B] uppercase">
                      {tb.title}
                    </p>
                    <table className="w-full text-left text-[11px]">
                      <thead>
                        <tr className="border-b border-[#E2E8F0] text-[#64748B]">
                          {tb.columns.map((col) => (
                            <th key={col} className="py-1 pr-2 font-medium">
                              {col}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {tb.rows.map((row, rIdx) => (
                          <tr key={rIdx} className="border-b border-[#F1F5F9]">
                            {row.map((cell, cIdx) => (
                              <td
                                key={cIdx}
                                className={`py-1 pr-2 ${cIdx > 0 ? "tabular-nums" : ""}`}
                              >
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ))}

                {m.structured?.suggested_actions?.map((act) => (
                  <div
                    key={act.id}
                    className="space-y-2 rounded border border-[#BFDBFE] bg-[#EFF6FF] p-2.5 text-[#1E3A8A]"
                  >
                    <p className="font-semibold">{act.preview_title}</p>
                    <p className="text-[11px]">{act.preview_summary}</p>
                    {act.status === "pending" ? (
                      <div className="flex gap-2">
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={confirmActionMutation.isPending}
                          onClick={() => confirmActionMutation.mutate(act.id)}
                        >
                          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                          Confirm
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => cancelActionMutation.mutate(act.id)}
                        >
                          Cancel
                        </Button>
                      </div>
                    ) : (
                      <p className="text-[11px] font-medium capitalize">{act.status}</p>
                    )}
                  </div>
                ))}

                {m.structured?.sources && m.structured.sources.length > 0 && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {m.structured.sources.map((src) => (
                      <Link
                        key={src.route}
                        to={src.route}
                        onClick={onClose}
                        className="rounded border border-[#E2E8F0] bg-[#F8FAFC] px-2 py-0.5 text-[11px] font-medium text-[#2563EB] hover:border-[#2563EB]"
                      >
                        {src.label} →
                      </Link>
                    ))}
                  </div>
                )}

                {m.role === "assistant" && (
                  <p className="text-[10px] font-medium text-[#64748B]">
                    {m.provider_name === "gemini_hybrid" || m.provider_name === "openai_hybrid"
                      ? "AI-assisted"
                      : m.provider_name === "deterministic_guard"
                        ? "Safety notice"
                        : m.response_type === "clarification"
                          ? "Needs more information"
                          : "Calculated from your records"}
                  </p>
                )}

                {m.structured?.warnings && m.structured.warnings.length > 0 && (
                  <div className="space-y-0.5 text-[10px] text-[#64748B]">
                    {m.structured.warnings.map((w, wIdx) => (
                      <p key={wIdx}>{w}</p>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))
        )}
        <div ref={endRef} />
      </div>

      {/* Input */}
      <div className="border-t border-[#E2E8F0] bg-white p-3 sm:rounded-b-xl">
        <div className="flex items-end gap-2">
          <textarea
            rows={1}
            aria-label="Ask CollectIQ message"
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSend();
              }
            }}
            placeholder="Ask about invoices, payments or cash flow..."
            className="max-h-24 flex-1 resize-none rounded-md border border-[#CBD5E1] px-3 py-2 text-xs text-[#0F172A] focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/20 focus:outline-none"
          />
          <button
            type="button"
            title={listening ? "Stop voice input" : "Voice input (browser speech)"}
            aria-label={listening ? "Stop voice input" : "Start voice input"}
            onClick={toggleVoice}
            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-md border ${
              listening
                ? "border-[#DC2626] bg-[#FEF2F2] text-[#DC2626]"
                : "border-[#E2E8F0] text-[#64748B] hover:bg-[#F8FAFC]"
            }`}
          >
            {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          </button>
          <button
            type="button"
            aria-label="Send message"
            disabled={!inputText.trim() || sendMutation.isPending}
            onClick={() => handleSend()}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-[#2563EB] text-white hover:bg-[#1D4ED8] disabled:opacity-50"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  );
}
