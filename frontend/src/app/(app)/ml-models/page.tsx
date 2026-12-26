"use client";

// Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { BrainCircuit, RefreshCcw, TriangleAlert } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";
import { roleLabel } from "@/lib/constants";
import { useCapabilities } from "@/hooks/use-capabilities";
import { PageTransition } from "@/components/common/page-transition";


// ML models — the registry of every prediction model (one or more per role). Retraining queues a
// run per model on labelled synthetic data; new versions are candidates until an administrator
// activates one that passed its validation gate. Nothing switches on automatically.
export default function MlModelsPage() {
  const qc = useQueryClient();
  const { can } = useCapabilities();
  const modelsQ = useQuery({ queryKey: ["ml-models"], queryFn: () => api.getMlModels() });

  const retrain = useMutation({
    mutationFn: api.retrainMlModels,
    onSuccess: (res) => {
      const done = res.jobs.filter((j) => j.status === "completed").length;
      toast.success(`Training requested for ${res.jobs.length} models`, {
        description: done ? `${done} finished; review them below.` : "Runs are queued on the ML worker; refresh in a few minutes.",
      });
      void qc.invalidateQueries({ queryKey: ["ml-models"] });
    },
    onError: (e) => toast.error(errorMessage(e, "Couldn't start training.")),
  });

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="ML models"
        subtitle="Per-role prediction models. Trained on labelled synthetic data and validated on held-out data; advisory only."
        actions={
          can("settings.manage") ? (
            <Button size="sm" className="h-9 gap-1.5 bg-purple text-xs text-white hover:bg-purple/90" disabled={retrain.isPending} onClick={() => retrain.mutate()}>
              <RefreshCcw className="h-3.5 w-3.5" /> {retrain.isPending ? "Requesting…" : "Retrain all"}
            </Button>
          ) : undefined
        }
      />
      {modelsQ.isLoading && (
        <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-40 w-full" />)}</div>
      )}
      {modelsQ.isError && (
        <Card><CardContent className="p-6 text-sm text-danger">{errorMessage(modelsQ.error, "Couldn't load the model registry.")}</CardContent></Card>
      )}
      {modelsQ.data && modelsQ.data.length === 0 && (
        <Card><CardContent className="p-6 text-sm text-muted-foreground">No models are registered yet.</CardContent></Card>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {(modelsQ.data ?? []).map((m) => (
          <Card key={m.task} className="shadow-card">
            <CardHeader className="flex-row items-start justify-between space-y-0 pb-2">
              <CardTitle className="flex items-center gap-2 text-sm text-foreground">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-purple-soft">
                  <BrainCircuit className="h-4 w-4 text-purple" />
                </span>
                {m.model}
              </CardTitle>
              <span className={m.status === "active" ? "rounded bg-success-soft px-1.5 py-0.5 text-[10px] font-medium text-success" : "rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"}>
                {m.status === "active" ? `active v${m.activeVersion}` : "rule fallback"}
              </span>
            </CardHeader>
            <CardContent className="space-y-2.5">
              <p className="text-[11px] text-muted-foreground">
                For {roleLabel(m.role)} · task <code>{m.task}</code> · {m.algorithm}
                {m.dataLabel ? ` · data: ${m.dataLabel}` : ""}
              </p>
              {Object.keys(m.metrics).length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {Object.entries(m.metrics).slice(0, 6).map(([k, v]) => (
                    <span key={k} className="rounded-md bg-purple-soft px-1.5 py-0.5 text-[10px] font-medium text-purple">{k.replace(/_/g, " ")} {v.toFixed(3)}</span>
                  ))}
                </div>
              ) : (
                <p className="text-[11px] text-muted-foreground">No active version: predictions use the documented rule.</p>
              )}
              {m.latestVersion !== null && (
                <p className="text-[11px] text-foreground/70">
                  Latest version v{m.latestVersion} ({m.latestStatus}).{" "}
                  {m.gateFailures.length === 0 ? "Passed its validation gate." : ""}
                </p>
              )}
              {m.gateFailures.length > 0 && (
                <p className="flex items-start gap-1.5 text-[11px] text-warning">
                  <TriangleAlert className="mt-0.5 h-3 w-3 shrink-0" /> {m.gateFailures.join("; ")}
                </p>
              )}
              {m.trainedAt && <p className="text-[10px] text-muted-foreground">Active since {new Date(m.trainedAt).toLocaleString()}</p>}
            </CardContent>
          </Card>
        ))}
      </div>
    </PageTransition>
  );
}
