"use client";

// Feature F23 / FR-23 — Report Export (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { Download, FileSpreadsheet, FileText, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api, errorMessage, type ReportExportRow } from "@/lib/api";

const KIND_LABEL: Record<string, string> = {
  workload: "Student workload", deadlines: "Course deadlines", extension_history: "Extension history",
  late_submissions: "Late submissions", risk_list: "At-risk students", department_workload: "Department workload",
};

/** Reports you requested (built by the server; files are kept for a limited time). */
export function ServerExports() {
  const q = useQuery({
    queryKey: ["report-exports"],
    queryFn: api.getReportExports,
    refetchInterval: (query) => ((query.state.data ?? []).some((r) => r.status === "queued" || r.status === "running") ? 2000 : false),
  });

  const download = async (r: ReportExportRow) => {
    try {
      await api.downloadReport(r.id, `${r.kind}-${r.created_at.slice(0, 10)}.${r.file_format}`);
    } catch (e) {
      toast.error(errorMessage(e, "Couldn't download the report."));
    }
  };

  return (
    <Card className="rounded-xl border border-border/70 p-4 shadow-card">
      <h3 className="text-sm font-semibold text-foreground">Your exports</h3>
      {q.isLoading && <p className="mt-3 text-xs text-muted-foreground">Loading…</p>}
      {q.isError && <p className="mt-3 text-xs text-danger">{errorMessage(q.error)}</p>}
      {q.data && q.data.length === 0 && <p className="mt-3 text-xs text-muted-foreground">No reports yet. Generate one to see it here.</p>}
      <ul className="mt-3 space-y-2">
        {(q.data ?? []).slice(0, 10).map((r) => (
          <li key={r.id} className="flex min-w-0 items-center justify-between gap-2 rounded-lg border border-border/60 px-3 py-2 text-xs">
            <span className="flex min-w-0 items-center gap-2">
              {r.file_format === "pdf" ? <FileText className="h-3.5 w-3.5 text-brand" /> : <FileSpreadsheet className="h-3.5 w-3.5 text-success" />}
              <span className="min-w-0">
                <span className="block truncate font-medium">{KIND_LABEL[r.kind] ?? r.kind}</span>
                <span className="text-[10px] text-muted-foreground">
                  {new Date(r.created_at).toLocaleString()} · {r.status === "ready" ? `${r.row_count ?? 0} rows` : r.status}
                  {r.error ? ` · ${r.error}` : ""}
                </span>
              </span>
            </span>
            {r.status === "ready" ? (
              <Button size="sm" variant="outline" className="h-7 shrink-0 gap-1 bg-card px-2 text-[11px]" onClick={() => void download(r)}>
                <Download className="h-3 w-3" /> Download
              </Button>
            ) : r.status === "failed" ? null : (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" aria-label="Building" />
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
