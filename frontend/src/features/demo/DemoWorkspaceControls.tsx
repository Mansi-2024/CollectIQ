import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Database,
  Download,
  FileDown,
  Loader2,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import { useEffect, useState } from "react";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
import { Button, ToastBanner } from "@/components/ui/Primitives";
import { ErrorBanner } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { apiRequest, getStoredToken } from "@/services/api";
import type { DemoFileItem, DemoStatusResponse, DemoWorkspaceResponse } from "@/types/api";
import { appEnv } from "@/utils/env";

const PROGRESS_STEPS = [
  "Creating isolated Sahyadri Precision Components workspace…",
  "Generating 50 customers, 500 invoices & 12-month payment history…",
  "Calculating payment behaviour, payment risk & cash flow forecast…",
];

async function triggerAuthenticatedDownload(filename: string): Promise<void> {
  const token = getStoredToken();
  const headers = new Headers();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const res = await fetch(`${appEnv.VITE_API_BASE_URL}/api/v1/demo/files/${filename}`, {
    headers,
  });
  if (!res.ok) {
    throw new Error(`Unable to download ${filename} (HTTP ${res.status}).`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function DemoFilesModal({
  open,
  onClose,
  files,
}: {
  open: boolean;
  onClose: () => void;
  files: DemoFileItem[];
}) {
  const [downloading, setDownloading] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function handleDownload(filename: string) {
    setErr(null);
    setDownloading(filename);
    try {
      await triggerAuthenticatedDownload(filename);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Download failed.");
    } finally {
      setDownloading(null);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Downloadable Demo Import Files">
      <div className="space-y-3">
        <p className="text-xs leading-relaxed text-[#64748B]">
          Sample files ready to test importing TallyPrime invoices, Zoho Books Excel files, customer
          payments, bank statements, and WhatsApp conversations. Invoice files contain new numbers
          so they will not duplicate existing sample bills.
        </p>
        {err && <ErrorBanner message={err} />}
        <div className="divide-y divide-[#E2E8F0] rounded-lg border border-[#E2E8F0]">
          {files.map((f) => (
            <div key={f.filename} className="flex items-start justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-[#0F172A]">{f.label}</p>
                <p className="mt-0.5 font-mono text-[11px] text-[#2563EB]">{f.filename}</p>
                <p className="mt-0.5 text-[11px] text-[#64748B]">{f.description}</p>
              </div>
              <Button
                variant="secondary"
                size="sm"
                disabled={downloading === f.filename}
                onClick={() => handleDownload(f.filename)}
              >
                {downloading === f.filename ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                Download
              </Button>
            </div>
          ))}
        </div>
      </div>
    </Modal>
  );
}

export function LoadDemoWorkspaceCard({ compact = false }: { compact?: boolean }) {
  const { applyAuthResponse, organization } = useAuth();
  const queryClient = useQueryClient();
  const [stepIdx, setStepIdx] = useState(0);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const demoStatusQuery = useQuery({
    queryKey: ["demo-status"],
    queryFn: () => apiRequest<DemoStatusResponse>("/api/v1/demo/status"),
    staleTime: 60_000,
  });

  const loadMutation = useMutation({
    mutationFn: () =>
      apiRequest<DemoWorkspaceResponse>("/api/v1/demo/workspace", {
        method: "POST",
      }),
    onSuccess: async (res) => {
      setErrMsg(null);
      await applyAuthResponse(res.auth);
      setSuccessMsg(
        res.created
          ? `Loaded ${res.summary.organization_name} with ${res.summary.counts.customers} customers and ${res.summary.counts.invoices} invoices.`
          : `Switched to existing ${res.summary.organization_name} synthetic workspace.`,
      );
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setSuccessMsg(null);
      setErrMsg(err instanceof Error ? err.message : "Failed to load demonstration workspace.");
    },
  });

  useEffect(() => {
    if (!loadMutation.isPending) {
      setStepIdx(0);
      return;
    }
    const timer = window.setInterval(() => {
      setStepIdx((prev) => (prev < PROGRESS_STEPS.length - 1 ? prev + 1 : prev));
    }, 1800);
    return () => window.clearInterval(timer);
  }, [loadMutation.isPending]);

  const status = demoStatusQuery.data;
  if (!status || !status.enabled || !status.is_allowed || organization?.is_demo) {
    return null;
  }

  return (
    <div
      className={`rounded-lg border border-[#BFDBFE] bg-[#EFF6FF] ${
        compact ? "p-4" : "mx-auto max-w-2xl p-6 text-center"
      }`}
    >
      <div
        className={`flex gap-3 ${
          compact
            ? "flex-col sm:flex-row sm:items-center sm:justify-between"
            : "flex-col items-center"
        }`}
      >
        <div className={compact ? "min-w-0 text-left" : "max-w-lg text-center"}>
          <div
            className={`inline-flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-[#1D4ED8] uppercase ${
              compact ? "" : "justify-center"
            }`}
          >
            <Database className="h-3.5 w-3.5" aria-hidden="true" />
            Isolated Synthetic Environment
          </div>
          <h3 className="mt-1 font-heading text-sm font-bold text-[#0F172A]">
            Sahyadri Precision Components
          </h3>
          <p className="mt-1 text-xs leading-relaxed text-[#475569]">
            Explore CollectIQ with realistic sample invoices, customers, payments and collection
            scenarios.
          </p>
        </div>

        <Button
          onClick={() => {
            setErrMsg(null);
            setSuccessMsg(null);
            loadMutation.mutate();
          }}
          disabled={loadMutation.isPending}
          className="shrink-0"
        >
          {loadMutation.isPending ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              Loading…
            </>
          ) : (
            <>
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              {status.has_demo_workspace
                ? "Open Demo Workspace"
                : status.access_mode === "all_authenticated"
                  ? "Explore Demo Workspace"
                  : "Load Demo Workspace"}
            </>
          )}
        </Button>
      </div>

      {loadMutation.isPending && (
        <div
          role="status"
          aria-live="polite"
          className="mt-3 flex items-center justify-center gap-2 rounded-md border border-[#BFDBFE] bg-white px-3 py-2 text-xs text-[#1D4ED8]"
        >
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
          <span>{PROGRESS_STEPS[stepIdx]}</span>
        </div>
      )}

      {successMsg && (
        <div className="mt-3 flex items-center justify-center gap-2 rounded-md border border-[#BBF7D0] bg-[#F0FDF4] px-3 py-2 text-xs text-[#15803D]">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{successMsg}</span>
        </div>
      )}

      {errMsg && (
        <div className="mt-3 text-left">
          <ErrorBanner message={errMsg} onRetry={() => loadMutation.mutate()} />
        </div>
      )}
    </div>
  );
}

export function DemoWorkspaceBanner() {
  const { organization, applyAuthResponse } = useAuth();
  const queryClient = useQueryClient();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const demoStatusQuery = useQuery({
    queryKey: ["demo-status"],
    queryFn: () => apiRequest<DemoStatusResponse>("/api/v1/demo/status"),
    enabled: Boolean(organization?.is_demo),
    staleTime: 60_000,
  });

  const resetMutation = useMutation({
    mutationFn: () =>
      apiRequest<DemoWorkspaceResponse>("/api/v1/demo/reset", {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      }),
    onSuccess: async (res) => {
      setConfirmOpen(false);
      setErrMsg(null);
      await applyAuthResponse(res.auth);
      setToast(
        `Demo workspace reset cleanly (${res.summary.counts.customers} customers, ${res.summary.counts.invoices} invoices).`,
      );
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setConfirmOpen(false);
      setErrMsg(err instanceof Error ? err.message : "Failed to reset demo workspace.");
    },
  });

  if (!organization?.is_demo) {
    return null;
  }

  const canReset = Boolean(demoStatusQuery.data?.enabled && demoStatusQuery.data?.is_allowed);
  const files = demoStatusQuery.data?.files ?? [];

  return (
    <>
      <div
        role="region"
        aria-label="Demo workspace indicator"
        className="border-b border-[#BFDBFE] bg-[#EFF6FF] px-4 py-2 sm:px-6 lg:px-8"
      >
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 rounded border border-[#93C5FD] bg-white px-2 py-0.5 text-[11px] font-semibold text-[#1E40AF]">
              <Database className="h-3 w-3" aria-hidden="true" />
              Demo workspace · Sample data
            </span>
            <span className="hidden text-[11px] text-[#1E3A8A] sm:inline">
              External messages and live payment links are turned off in this sample workspace.
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {files.length > 0 && (
              <button
                type="button"
                onClick={() => setFilesOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#93C5FD] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1D4ED8] hover:bg-[#DBEAFE] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
              >
                <FileDown className="h-3 w-3" aria-hidden="true" />
                Sample Files
              </button>
            )}
            {canReset && (
              <button
                type="button"
                onClick={() => setConfirmOpen(true)}
                disabled={resetMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#93C5FD] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1D4ED8] hover:bg-[#DBEAFE] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none disabled:opacity-60"
              >
                {resetMutation.isPending ? (
                  <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                ) : (
                  <RotateCcw className="h-3 w-3" aria-hidden="true" />
                )}
                Reset Demo Data
              </button>
            )}
          </div>
        </div>
        {toast && (
          <div className="mx-auto mt-2 max-w-[1440px]">
            <ToastBanner message={toast} onDismiss={() => setToast(null)} />
          </div>
        )}
        {errMsg && (
          <div className="mx-auto mt-2 max-w-[1440px]">
            <ErrorBanner message={errMsg} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title="Reset synthetic demo workspace?"
        description="This permanently resets ONLY your isolated Sahyadri Precision Components synthetic demo workspace and rebuilds fresh 12-month sample records. Your real business organizations will NOT be touched."
        confirmLabel="Reset Demo Data"
        confirmVariant="primary"
        isPending={resetMutation.isPending}
        onConfirm={() => resetMutation.mutate()}
        onClose={() => setConfirmOpen(false)}
      />

      <DemoFilesModal open={filesOpen} onClose={() => setFilesOpen(false)} files={files} />
    </>
  );
}
