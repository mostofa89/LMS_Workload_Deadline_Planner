"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errorMessage } from "@/lib/api";
import type { SystemThreshold } from "@/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Gauge, BellRing, ArrowUpRight, Clock } from "lucide-react";

// ============================================================
// Admin — configuration: system thresholds grouped by category,
// editable with per-card save (api.updateSystemThreshold)
// ============================================================

const CATEGORY_META: Record<SystemThreshold["category"], { title: string; icon: typeof Gauge; blurb: string }> = {
  workload: { title: "Workload", icon: Gauge, blurb: "Weekly study-load guardrails shown to students and advisors" },
  reminders: { title: "Reminders", icon: BellRing, blurb: "How often students are nudged before deadlines" },
  escalation: { title: "Escalation", icon: ArrowUpRight, blurb: "When advisors are pulled into the loop" },
  late_policy: { title: "Late policy", icon: Clock, blurb: "Institution-wide default penalties and windows" },
};

const CATEGORIES: SystemThreshold["category"][] = ["workload", "reminders", "escalation", "late_policy"];

function ThresholdCard({ threshold }: { threshold: SystemThreshold }) {
  const queryClient = useQueryClient();
  const [value, setValue] = useState(threshold.value);

  const saveMut = useMutation({
    mutationFn: () => api.updateSystemThreshold(threshold.id, value),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["system-thresholds"] });
      queryClient.invalidateQueries({ queryKey: ["admin-settings"] });
      toast.success("Threshold saved", {
        description: `${updated?.name} set to ${value} ${updated?.unit}.`,
      });
    },
    onError: (e) => toast.error("Could not save the threshold", { description: errorMessage(e) }),
  });

  const dirty = value !== threshold.value;

  return (
    <div className="rounded-lg border border-border/70 bg-card p-4 shadow-card transition-shadow hover:shadow-card-hover">
      <p className="text-xs font-semibold text-foreground">{threshold.name}</p>
      <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{threshold.description}</p>
      <div className="mt-3 flex items-end gap-2">
        <div className="flex-1">
          <label htmlFor={`th-${threshold.id}`} className="sr-only">{threshold.name} value</label>
          <Input
            id={`th-${threshold.id}`}
            type="number"
            min={0}
            className="h-8 bg-card text-xs"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </div>
        <span className="pb-1.5 text-[11px] text-muted-foreground">{threshold.unit}</span>
        <Button
          size="sm"
          className="h-8 bg-brand text-xs text-white hover:bg-brand/90"
          disabled={!dirty || saveMut.isPending}
          onClick={() => saveMut.mutate()}
        >
          {saveMut.isPending ? "Saving…" : "Save"}
        </Button>
      </div>
    </div>
  );
}

export function ConfigThresholds() {
  const thQ = useQuery({ queryKey: ["system-thresholds"], queryFn: () => api.getSystemThresholds() });

  if (thQ.isLoading) {
    return (
      <div className="grid gap-3 md:grid-cols-2">
        {Array.from({ length: 4 }).map((_, i) => <div key={i} className="h-36 animate-pulse rounded-xl bg-muted" />)}
      </div>
    );
  }

  const thresholds = thQ.data ?? [];

  return (
    <div className="space-y-5">
      {CATEGORIES.map((cat) => {
        const meta = CATEGORY_META[cat];
        const items = thresholds.filter((t) => t.category === cat);
        if (!items.length) return null;
        const Icon = meta.icon;
        return (
          <section key={cat}>
            <div className="mb-2 flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-soft text-brand">
                <Icon className="h-3.5 w-3.5" />
              </span>
              <div>
                <h3 className="text-xs font-semibold text-foreground">{meta.title}</h3>
                <p className="text-[11px] text-muted-foreground">{meta.blurb}</p>
              </div>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              {items.map((t) => <ThresholdCard key={t.id} threshold={t} />)}
            </div>
          </section>
        );
      })}
    </div>
  );
}
