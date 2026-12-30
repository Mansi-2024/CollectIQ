import { useQuery } from "@tanstack/react-query";
import { History } from "lucide-react";
import { useState } from "react";
import { Drawer } from "@/components/ui/Overlay";
import { SearchInput, Select, TableShell } from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable } from "@/components/ui/States";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { REPORTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { AuditLogItem } from "@/types/api";
import { formatShortDate } from "@/utils/format";

export function AuditLogsPage() {
  const [search, setSearch] = useState("");
  const [entityFilter, setEntityFilter] = useState("");
  const [actorFilter, setActorFilter] = useState("");
  const [selected, setSelected] = useState<AuditLogItem | null>(null);

  const logsQuery = useQuery({
    queryKey: ["audit-logs"],
    queryFn: () => apiRequest<AuditLogItem[]>("/api/v1/audit-logs?limit=200"),
  });

  const items = logsQuery.data ?? [];
  const entityTypes = Array.from(new Set(items.map((i) => i.entity_type))).sort();
  const actorTypes = Array.from(new Set(items.map((i) => i.actor_type))).sort();
  const q = search.trim().toLowerCase();

  const filtered = items.filter((log) => {
    if (entityFilter && log.entity_type !== entityFilter) return false;
    if (actorFilter && log.actor_type !== actorFilter) return false;
    if (
      q &&
      !log.action.toLowerCase().includes(q) &&
      !log.entity_type.toLowerCase().includes(q) &&
      !(log.entity_id ?? "").toLowerCase().includes(q) &&
      !JSON.stringify(log.after_summary ?? {})
        .toLowerCase()
        .includes(q)
    ) {
      return false;
    }
    return true;
  });

  return (
    <WorkspaceLayout
      title="Activity log"
      subtitle="Full timeline of invoices, payments, imports, approvals, and workspace changes"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Reports", to: "/reports" },
        { label: "Activity log" },
      ]}
    >
      <div className="space-y-4">
        <SectionSubNav ariaLabel="Reports sections" items={REPORTS_SUBNAV} />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              value={search}
              onChange={setSearch}
              placeholder="Search action, entity ID, or payload"
              className="w-full sm:w-72"
            />
            <Select
              aria-label="Filter by entity type"
              value={entityFilter}
              onChange={(e) => setEntityFilter(e.target.value)}
              className="w-auto py-1.5 text-xs"
            >
              <option value="">All entities</option>
              {entityTypes.map((et) => (
                <option key={et} value={et}>
                  {et}
                </option>
              ))}
            </Select>
            <Select
              aria-label="Filter by actor type"
              value={actorFilter}
              onChange={(e) => setActorFilter(e.target.value)}
              className="w-auto py-1.5 text-xs"
            >
              <option value="">All actors</option>
              {actorTypes.map((at) => (
                <option key={at} value={at}>
                  {at}
                </option>
              ))}
            </Select>
          </div>
          <span className="tabular-nums text-xs text-[#64748B]">{filtered.length} events</span>
        </div>

        {logsQuery.isLoading && <SkeletonTable rows={6} cols={5} />}
        {logsQuery.isError && (
          <ErrorBanner
            message={
              logsQuery.error instanceof Error
                ? logsQuery.error.message
                : "Could not load audit logs."
            }
            onRetry={() => logsQuery.refetch()}
          />
        )}
        {!logsQuery.isLoading && !logsQuery.isError && filtered.length === 0 && (
          <EmptyState
            icon={<History className="h-5 w-5" aria-hidden="true" />}
            title="No audit events match"
            description="Every customer, invoice, payment, reversal, approval, and import action is logged automatically."
          />
        )}
        {filtered.length > 0 && (
          <TableShell>
            <table className="w-full min-w-[760px] text-left text-xs">
              <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                <tr>
                  <th className="px-4 py-3">Timestamp</th>
                  <th className="px-4 py-3">Action</th>
                  <th className="px-4 py-3">Actor</th>
                  <th className="px-4 py-3">Entity</th>
                  <th className="px-4 py-3">Summary</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {filtered.map((log) => (
                  <tr key={log.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-4 py-3 whitespace-nowrap text-[#64748B]">
                      {formatShortDate(log.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => setSelected(log)}
                        className="font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                      >
                        {log.action}
                      </button>
                    </td>
                    <td className="px-4 py-3 text-[#475569] capitalize">{log.actor_type}</td>
                    <td className="px-4 py-3 text-[#64748B] capitalize">{log.entity_type}</td>
                    <td className="max-w-md truncate px-4 py-3 font-mono text-[11px] text-[#64748B]">
                      {log.after_summary ? JSON.stringify(log.after_summary) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableShell>
        )}
      </div>

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected?.action ?? "Audit Event"}
        subtitle={
          selected
            ? `${selected.entity_type} · ${new Date(selected.created_at).toLocaleString("en-IN")}`
            : ""
        }
        widthClass="max-w-lg"
      >
        {selected && (
          <div className="space-y-4 text-xs">
            <dl className="grid grid-cols-2 gap-3">
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <dt className="text-[#64748B]">Actor Type</dt>
                <dd className="mt-1 font-semibold text-[#0F172A] capitalize">
                  {selected.actor_type}
                </dd>
              </div>
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <dt className="text-[#64748B]">Entity</dt>
                <dd className="mt-1 font-semibold text-[#0F172A] capitalize">
                  {selected.entity_type}
                </dd>
              </div>
              <div className="col-span-2 rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <dt className="text-[#64748B]">Entity ID / Request ID</dt>
                <dd className="mt-1 break-all font-mono text-[11px] text-[#0F172A]">
                  {selected.entity_id ?? "—"} · {selected.request_id ?? "—"}
                </dd>
              </div>
            </dl>
            {selected.before_summary && (
              <div>
                <p className="mb-1 text-[10px] font-semibold text-[#64748B] uppercase">Before</p>
                <pre className="overflow-x-auto rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-[11px] text-[#0F172A]">
                  {JSON.stringify(selected.before_summary, null, 2)}
                </pre>
              </div>
            )}
            <div>
              <p className="mb-1 text-[10px] font-semibold text-[#64748B] uppercase">After</p>
              <pre className="overflow-x-auto rounded-md border border-[#E2E8F0] bg-[#0F172A] p-3 text-[11px] text-[#E2E8F0]">
                {JSON.stringify(selected.after_summary ?? {}, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </Drawer>
    </WorkspaceLayout>
  );
}
