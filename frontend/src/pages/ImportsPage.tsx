import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileSpreadsheet, Upload } from "lucide-react";
import { useState, type ChangeEvent, type DragEvent } from "react";
import {
  Button,
  Card,
  InsightPanel,
  SectionHeader,
  Select,
  TableShell,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { INVOICES_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { DemoFilesModal } from "@/features/demo/DemoWorkspaceControls";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest, getStoredToken } from "@/services/api";
import type { DemoStatusResponse, ImportJobItem } from "@/types/api";
import { appEnv } from "@/utils/env";
import { formatShortDate } from "@/utils/format";

const SOURCE_OPTIONS = [
  { id: "tally", label: "TallyPrime", desc: "Voucher / sales & receipt exports" },
  { id: "zoho", label: "Zoho Books", desc: "Invoice & customer payment CSV/XLSX" },
  { id: "generic", label: "Generic CSV/Excel", desc: "Auto-mapped spreadsheets" },
  { id: "pdf", label: "PDF Invoice", desc: "Digital text PDF extraction" },
] as const;

const STEPS = [
  "1. Upload File",
  "2. Detected Columns",
  "3. Confirm Mappings",
  "4. Preview & Validate",
  "5. Commit Valid",
  "6. Review Results",
];

export function ImportsPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [sourcePreset, setSourcePreset] = useState<"tally" | "zoho" | "generic" | "pdf">("tally");
  const [importType, setImportType] = useState<"invoices" | "payments">("invoices");
  const [activeJob, setActiveJob] = useState<ImportJobItem | null>(null);
  const [draftMapping, setDraftMapping] = useState<Record<string, string>>({});
  const [dragging, setDragging] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [commitSuccess, setCommitSuccess] = useState<string | null>(null);
  const [demoFilesOpen, setDemoFilesOpen] = useState(false);

  const demoStatusQuery = useQuery({
    queryKey: ["demo-status"],
    queryFn: () => apiRequest<DemoStatusResponse>("/api/v1/demo/status"),
    staleTime: 60_000,
  });

  const jobsQuery = useQuery({
    queryKey: ["imports"],
    queryFn: () => apiRequest<ImportJobItem[]>("/api/v1/imports"),
  });

  const capsQuery = useQuery({
    queryKey: ["ingestion-capabilities"],
    queryFn: () =>
      apiRequest<{ supported_formats: string[]; ocr_available: boolean }>(
        "/api/v1/imports/capabilities",
      ),
  });

  const templatesQuery = useQuery({
    queryKey: ["import-templates"],
    queryFn: () =>
      apiRequest<{
        builtin: Array<{
          slug: string;
          name: string;
          adapter: string;
          status: string;
          sample_file: string | null;
          notes: string;
        }>;
      }>("/api/v1/imports/templates"),
  });

  const uploadMutation = useMutation({
    mutationFn: async (file: File) => {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("import_type", sourcePreset === "pdf" ? "invoices" : importType);
      formData.append("source_preset", sourcePreset);
      return apiRequest<ImportJobItem>("/api/v1/imports/upload", {
        method: "POST",
        body: formData,
      });
    },
    onSuccess: (job) => {
      setActiveJob(job);
      setDraftMapping(job.column_mapping);
      setUploadError(null);
      setCommitSuccess(null);
      queryClient.invalidateQueries({ queryKey: ["imports"] });
    },
    onError: (err) => setUploadError(err instanceof Error ? err.message : "Upload failed."),
  });

  const mappingMutation = useMutation({
    mutationFn: (jobId: string) =>
      apiRequest<ImportJobItem>(`/api/v1/imports/${jobId}/mapping`, {
        method: "PATCH",
        body: JSON.stringify({ column_mapping: draftMapping }),
      }),
    onSuccess: (job) => {
      setActiveJob(job);
      setDraftMapping(job.column_mapping);
      setUploadError(null);
      setCommitSuccess("Column mappings updated and preview re-validated.");
      queryClient.invalidateQueries({ queryKey: ["imports"] });
    },
    onError: (err) => setUploadError(err instanceof Error ? err.message : "Mapping update failed."),
  });

  const commitMutation = useMutation({
    mutationFn: (jobId: string) =>
      apiRequest<ImportJobItem>(`/api/v1/imports/${jobId}/commit`, { method: "POST" }),
    onSuccess: (job) => {
      setActiveJob(job);
      queryClient.invalidateQueries({ queryKey: ["imports"] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["payments"] });
      queryClient.invalidateQueries({ queryKey: ["customers"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      const sum = job.committed_summary;
      if (sum?.import_type === "payments") {
        setCommitSuccess(
          `Payments committed: ${sum.payments_created ?? 0} recorded, ${sum.matched_allocations ?? 0} matched, ${sum.manual_review_count ?? 0} flagged for manual review.`,
        );
      } else {
        setCommitSuccess(
          `Invoices committed: ${sum?.invoices_created ?? 0} created, ${sum?.customers_created ?? 0} customers added, ${sum?.invoices_skipped_duplicate ?? 0} duplicates skipped.`,
        );
      }
    },
    onError: (err) => setUploadError(err instanceof Error ? err.message : "Commit failed."),
  });

  async function downloadErrorCsv(jobId: string) {
    const token = getStoredToken();
    const res = await fetch(`${appEnv.VITE_API_BASE_URL}/api/v1/imports/${jobId}/errors/export`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `import_errors_${jobId}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    uploadMutation.mutate(file);
    e.target.value = "";
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) uploadMutation.mutate(file);
  }

  const activeStep = !activeJob
    ? 0
    : activeJob.status === "committed"
      ? 5
      : activeJob.status === "preview_ready"
        ? 3
        : 1;

  const jobs = jobsQuery.data ?? [];

  return (
    <WorkspaceLayout
      title="Import data"
      subtitle="Upload TallyPrime, Zoho Books, Excel, CSV, or digital PDF invoices and customer payment files"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Invoices", to: "/invoices" },
        { label: "Import data" },
      ]}
      actions={
        (demoStatusQuery.data?.files?.length ?? 0) > 0 && (
          <Button variant="secondary" onClick={() => setDemoFilesOpen(true)}>
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Sample files
          </Button>
        )
      }
    >
      <SectionSubNav ariaLabel="Invoices sections" items={INVOICES_SUBNAV} />
      <div className="space-y-5">
        {/* Guided 6-Step Progress Bar */}
        <ol className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {STEPS.map((label, idx) => {
            const done = idx < activeStep || (activeJob?.status === "committed" && idx === 5);
            const current = idx === activeStep && !done;
            return (
              <li
                key={label}
                className={`rounded-md border px-3 py-2 text-[11px] font-medium ${
                  done
                    ? "border-[#BBF7D0] bg-[#F0FDF4] text-[#15803D]"
                    : current
                      ? "border-[#BFDBFE] bg-[#EFF6FF] text-[#1D4ED8]"
                      : "border-[#E2E8F0] bg-white text-[#64748B]"
                }`}
              >
                {label}
              </li>
            );
          })}
        </ol>

        {capsQuery.data && !capsQuery.data.ocr_available && (
          <InsightPanel tone="warning" title="Scanned PDF OCR is currently unavailable">
            Digital PDFs with embedded text, `.csv`, and `.xlsx` files are supported. Legacy `.xls`
            files require conversion to `.xlsx` or `.csv`.
          </InsightPanel>
        )}

        {uploadError && <ErrorBanner message={uploadError} />}
        {commitSuccess && (
          <ToastBanner message={commitSuccess} onDismiss={() => setCommitSuccess(null)} />
        )}

        {canWrite && (
          <Card>
            <SectionHeader
              title="Select Source & Upload File"
              description="SHA-256 duplicate checks and row-level validation run before any record touches the ledger."
            />
            <div className="space-y-4 p-5">
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                {SOURCE_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setSourcePreset(opt.id)}
                    className={`rounded-md border p-3 text-left transition-colors ${
                      sourcePreset === opt.id
                        ? "border-[#2563EB] bg-[#EFF6FF]"
                        : "border-[#E2E8F0] bg-white hover:bg-[#F8FAFC]"
                    }`}
                  >
                    <p className="text-xs font-semibold text-[#0F172A]">{opt.label}</p>
                    <p className="mt-0.5 text-[11px] text-[#64748B]">{opt.desc}</p>
                  </button>
                ))}
              </div>

              {sourcePreset !== "pdf" && (
                <div className="flex items-center gap-2 text-xs">
                  <span className="font-medium text-[#64748B]">Dataset type:</span>
                  {(["invoices", "payments"] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setImportType(t)}
                      className={`rounded border px-3 py-1 font-medium capitalize ${
                        importType === t
                          ? "border-[#2563EB] bg-[#EFF6FF] text-[#2563EB]"
                          : "border-[#E2E8F0] text-[#64748B]"
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                </div>
              )}

              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
                className={`flex flex-col items-start justify-between gap-4 rounded-md border-2 border-dashed p-6 transition-colors sm:flex-row sm:items-center ${
                  dragging ? "border-[#2563EB] bg-[#EFF6FF]" : "border-[#CBD5E1] bg-[#F8FAFC]"
                }`}
              >
                <div>
                  <p className="text-xs font-semibold text-[#0F172A]">
                    Drop your{" "}
                    {sourcePreset === "pdf"
                      ? "Digital PDF Invoice"
                      : `${sourcePreset.toUpperCase()} ${importType}`}{" "}
                    file here, or browse
                  </p>
                  <p className="mt-0.5 text-[11px] text-[#64748B]">
                    Supported: `.csv`, `.xlsx`, `.pdf` (max 10 MB).
                  </p>
                </div>
                <label className="inline-flex cursor-pointer items-center gap-2 rounded-md bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]">
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{uploadMutation.isPending ? "Analyzing…" : "Choose File"}</span>
                  <input
                    type="file"
                    accept=".csv,.xlsx,.pdf"
                    onChange={handleFileChange}
                    disabled={uploadMutation.isPending}
                    className="sr-only"
                  />
                </label>
              </div>
            </div>
          </Card>
        )}

        {activeJob && (
          <Card className="overflow-hidden">
            <SectionHeader
              title={`Preview: ${activeJob.file_name}`}
              description={`Type: ${activeJob.import_type.toUpperCase()} · Preset: ${activeJob.source_preset.toUpperCase()} · ${activeJob.valid_rows} valid / ${activeJob.total_rows} total · ${activeJob.duplicate_rows} duplicates · ${activeJob.error_rows} errors`}
              actions={
                <>
                  <StatusBadge status={activeJob.status} />
                  {activeJob.validation_errors.length > 0 && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => downloadErrorCsv(activeJob.id)}
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      Export Issues CSV
                    </Button>
                  )}
                  {canWrite && activeJob.status === "preview_ready" && activeJob.valid_rows > 0 && (
                    <Button
                      variant="primary"
                      size="md"
                      disabled={commitMutation.isPending}
                      onClick={() => commitMutation.mutate(activeJob.id)}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      {commitMutation.isPending
                        ? "Committing…"
                        : `Commit ${activeJob.valid_rows} Valid Rows`}
                    </Button>
                  )}
                </>
              }
            />

            {activeJob.is_duplicate_file && (
              <div className="border-b border-[#FDE68A] bg-[#FFFBEB] px-5 py-2.5 text-xs text-[#92400E]">
                Identical file hash (SHA-256) was previously committed in this organization.
              </div>
            )}

            {/* Editable Column Mapping Confirmation */}
            {Object.keys(activeJob.column_mapping).length > 0 &&
              activeJob.detected_headers.length > 0 && (
                <div className="border-b border-[#E2E8F0] bg-[#F8FAFC] px-5 py-4">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold text-[#0F172A]">
                        Column Mapping Confirmation
                      </p>
                      <p className="text-[11px] text-[#64748B]">
                        Verify detected source headers mapped to CollectIQ fields.
                      </p>
                    </div>
                    {canWrite && activeJob.status === "preview_ready" && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={mappingMutation.isPending}
                        onClick={() => mappingMutation.mutate(activeJob.id)}
                      >
                        {mappingMutation.isPending ? "Re-validating…" : "Apply Mapping Changes"}
                      </Button>
                    )}
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                    {Object.entries(draftMapping).map(([target, src]) => (
                      <div
                        key={target}
                        className="flex items-center justify-between gap-2 rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-xs"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-semibold text-[#0F172A]">{target}</p>
                          <p className="text-[10px] text-[#2563EB]">
                            {activeJob.mapping_confidence[target] ?? "auto"}
                          </p>
                        </div>
                        <Select
                          aria-label={`Source column for ${target}`}
                          value={src}
                          disabled={!canWrite || activeJob.status !== "preview_ready"}
                          onChange={(e) =>
                            setDraftMapping((prev) => ({ ...prev, [target]: e.target.value }))
                          }
                          className="w-36 py-1 text-xs"
                        >
                          {activeJob.detected_headers.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </Select>
                      </div>
                    ))}
                  </div>
                </div>
              )}

            {activeJob.validation_errors.length > 0 && (
              <div className="border-b border-[#FECACA] bg-[#FEF2F2] px-5 py-3 text-xs text-[#991B1B]">
                <p className="font-semibold">
                  Validation Issues ({activeJob.validation_errors.length})
                </p>
                <ul className="mt-1 space-y-0.5">
                  {activeJob.validation_errors.slice(0, 8).map((err, i) => (
                    <li key={i}>
                      Row {err.row} ({err.field}): {err.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {activeJob.preview_rows.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-2.5">Invoice #</th>
                      <th className="px-4 py-2.5">Customer</th>
                      <th className="px-4 py-2.5">Date</th>
                      <th className="px-4 py-2.5 text-right">Amount</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {activeJob.preview_rows.slice(0, 10).map((row, idx) => (
                      <tr key={idx}>
                        <td className="px-4 py-2.5 font-medium text-[#0F172A]">
                          {String(row.invoice_number ?? "—")}
                        </td>
                        <td className="px-4 py-2.5 text-[#111827]">
                          {String(row.customer_name ?? "—")}
                        </td>
                        <td className="px-4 py-2.5 text-[#64748B]">
                          {String(row.invoice_date ?? row.payment_date ?? "—")}
                        </td>
                        <td className="tabular-nums px-4 py-2.5 text-right font-semibold text-[#0F172A]">
                          ₹{String(row.total_amount ?? row.amount ?? "0.00")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        )}

        <div>
          <h2 className="mb-3 font-heading text-sm font-semibold text-[#0F172A]">Import History</h2>
          {jobsQuery.isLoading && <SkeletonTable rows={3} cols={5} />}
          {jobsQuery.isError && (
            <ErrorBanner
              message="Could not load import history."
              onRetry={() => jobsQuery.refetch()}
            />
          )}
          {!jobsQuery.isLoading && !jobsQuery.isError && jobs.length === 0 && (
            <EmptyState
              icon={<FileSpreadsheet className="h-5 w-5" aria-hidden="true" />}
              title="No import jobs yet"
              description="Uploaded Tally, Zoho Books, CSV/XLSX, and PDF jobs appear here with full audit history."
            />
          )}
          {jobs.length > 0 && (
            <TableShell>
              <table className="w-full min-w-[680px] text-left text-xs">
                <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                  <tr>
                    <th className="px-4 py-3">File</th>
                    <th className="px-4 py-3">Type / Preset</th>
                    <th className="px-4 py-3 text-right">Valid / Total</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Uploaded</th>
                    <th className="px-4 py-3 text-right">View</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {jobs.map((job) => (
                    <tr key={job.id} className="hover:bg-[#F8FAFC]">
                      <td className="px-4 py-3 font-medium text-[#0F172A]">{job.file_name}</td>
                      <td className="px-4 py-3 text-[#64748B] uppercase">
                        {job.import_type} · {job.source_preset}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right text-[#0F172A]">
                        {job.valid_rows} / {job.total_rows}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={job.status} />
                      </td>
                      <td className="px-4 py-3 text-[#64748B]">
                        {formatShortDate(job.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            setActiveJob(job);
                            setDraftMapping(job.column_mapping);
                          }}
                        >
                          Inspect
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableShell>
          )}
        </div>

        <Card>
          <SectionHeader
            title="Accounting Export Templates (Tally-First)"
            description="Download documented CSV formats for TallyPrime, Zoho Books, and Bank Statements. BUSY adapter stays modular for future release."
          />
          <div className="grid grid-cols-1 gap-3 p-5 md:grid-cols-2 lg:grid-cols-3">
            {(templatesQuery.data?.builtin ?? []).map((tpl) => (
              <div
                key={tpl.slug}
                className="flex flex-col justify-between rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 text-xs"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-semibold text-[#0F172A]">{tpl.name}</p>
                    <StatusBadge
                      status={
                        tpl.status === "supported_export"
                          ? "active"
                          : tpl.status === "template_ready"
                            ? "configured"
                            : "not_configured"
                      }
                      label={
                        tpl.status === "supported_export"
                          ? "Supported"
                          : tpl.status === "template_ready"
                            ? "Template"
                            : "Future"
                      }
                    />
                  </div>
                  <p className="mt-1.5 text-[11px] text-[#64748B]">{tpl.notes}</p>
                </div>
                {tpl.sample_file && (
                  <a
                    href={`${appEnv.VITE_API_BASE_URL}/api/v1/imports/templates/${tpl.slug}/sample`}
                    download={tpl.sample_file}
                    className="mt-3 inline-flex items-center gap-1 text-[11px] font-semibold text-[#2563EB] hover:underline"
                  >
                    <Download className="h-3 w-3" aria-hidden="true" />
                    Download {tpl.sample_file}
                  </a>
                )}
              </div>
            ))}
          </div>
        </Card>
      </div>
      <DemoFilesModal
        open={demoFilesOpen}
        onClose={() => setDemoFilesOpen(false)}
        files={demoStatusQuery.data?.files ?? []}
      />
    </WorkspaceLayout>
  );
}
