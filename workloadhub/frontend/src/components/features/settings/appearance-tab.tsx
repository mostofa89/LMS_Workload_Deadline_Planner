"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)

import { useEffect, useState } from "react";
import { Check, Moon, Palette, Sun } from "lucide-react";
import { toast } from "sonner";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { SettingsCard } from "./settings-ui";
import { applyTheme as applyThemeToPage, currentTheme } from "@/lib/theme";

// ============================================================
// W2-C — Settings · Appearance tab: live theme toggle (best-
// effort dark mode), interface density demo and locked brand
// accent preview.
// ============================================================

const DENSITY_KEY = "workloadhub.density";

const ACCENTS = [
  { name: "WorkloadHub blue", hex: "#1A56DB", active: true },
  { name: "Navy", hex: "#0C2B64", active: false },
  { name: "Amber", hex: "#F59E0B", active: false },
  { name: "Violet", hex: "#8B5CF6", active: false },
];

export function AppearanceTab() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");
  const [hydrated, setHydrated] = useState(false);

  // Restore persisted preferences (client-only, async to avoid sync setState in effect)
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const d = window.localStorage.getItem(DENSITY_KEY);
        if (!cancelled) setTheme(currentTheme());
        if (!cancelled && (d === "compact" || d === "comfortable")) setDensity(d);
      } catch {
        // storage unavailable
      }
      if (!cancelled) setHydrated(true);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const applyTheme = (next: "light" | "dark") => {
    setTheme(next);
    applyThemeToPage(next);
    toast.success(next === "dark" ? "Dark mode enabled" : "Light mode enabled", {
      description: next === "dark"
        ? "Dark mode is best-effort — some analytical panels remain light-optimized."
        : "Back to the default institutional light theme.",
    });
  };

  const applyDensity = (next: "comfortable" | "compact") => {
    setDensity(next);
    try {
      window.localStorage.setItem(DENSITY_KEY, next);
    } catch {
      // ignore
    }
    toast.success(`Density set to ${next === "compact" ? "Compact" : "Comfortable"}`, {
      description: "The preview card below reflects the change immediately.",
    });
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {/* Theme */}
      <SettingsCard title="Theme" description="Choose how WorkloadHub looks on this device" action={<Palette className="h-4 w-4 text-brand" />}>
        <RadioGroup value={theme} onValueChange={(v) => applyTheme(v as "light" | "dark")} className="grid grid-cols-2 gap-3">
          {(
            [
              { value: "light", label: "Light", desc: "Default institutional theme", icon: Sun },
              { value: "dark", label: "Dark", desc: "Low-light friendly", icon: Moon },
            ] as const
          ).map((opt) => (
            <label
              key={opt.value}
              htmlFor={`theme-${opt.value}`}
              className={cn(
                "flex cursor-pointer flex-col gap-3 rounded-xl border p-4 transition-colors",
                theme === opt.value ? "border-brand bg-brand-soft/50 ring-1 ring-brand/40" : "border-border/70 bg-card hover:border-brand/40",
              )}
            >
              <div className="flex items-center justify-between">
                <opt.icon className={cn("h-4 w-4", theme === opt.value ? "text-brand" : "text-muted-foreground")} />
                <RadioGroupItem id={`theme-${opt.value}`} value={opt.value} />
              </div>
              <div>
                <p className="text-[13px] font-semibold text-foreground">{opt.label}</p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">{opt.desc}</p>
              </div>
            </label>
          ))}
        </RadioGroup>
        {hydrated && theme === "dark" && (
          <p className="mt-3 rounded-lg bg-warning-soft px-3 py-2 text-[11px] leading-relaxed text-warning">
            Dark mode is best-effort: charts and the navy analytical panels are tuned for light backgrounds and may keep their light styling.
          </p>
        )}
      </SettingsCard>

      {/* Density */}
      <SettingsCard title="Interface density" description="How much breathing room list views get">
        <Select value={density} onValueChange={(v) => applyDensity(v as "comfortable" | "compact")}>
          <SelectTrigger className="w-[200px] bg-card text-xs" aria-label="Interface density">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="comfortable">Comfortable (14px base)</SelectItem>
            <SelectItem value="compact">Compact (13px base)</SelectItem>
          </SelectContent>
        </Select>

        {/* Sample card demonstrating density */}
        <div
          className={cn(
            "mt-4 rounded-xl border border-border/70 bg-card shadow-card",
            density === "compact" ? "text-[13px]" : "text-sm",
          )}
          aria-label="Density preview"
        >
          <div className={cn("flex items-center justify-between border-b border-border/70", density === "compact" ? "p-3" : "p-4")}>
            <div>
              <p className="font-semibold text-foreground">Neural Network Lab Report</p>
              <p className={cn("text-muted-foreground", density === "compact" ? "text-[11px]" : "text-xs")}>CS-4021 · Due Friday, 23:59</p>
            </div>
            <span className={cn("rounded-full bg-brand-soft px-2.5 py-1 font-medium text-brand", density === "compact" ? "text-[10px]" : "text-[11px]")}>
              On track
            </span>
          </div>
          <div className={cn(density === "compact" ? "space-y-1.5 p-3" : "space-y-2 p-4")}>
            <p className="text-muted-foreground">Estimated effort: 8h · Weightage: 20%</p>
            <p className="text-muted-foreground">Late policy: 5% per 24h, max 5 days</p>
          </div>
        </div>
      </SettingsCard>

      {/* Accent preview (locked) */}
      <SettingsCard
        title="Accent color"
        description="Brand accent is managed by your institution"
        className="lg:col-span-2"
      >
        <div className="flex flex-wrap gap-3">
          {ACCENTS.map((a) => (
            <div
              key={a.name}
              className={cn(
                "flex items-center gap-2.5 rounded-full border py-1.5 pl-1.5 pr-4",
                a.active ? "border-brand/40 bg-brand-soft/60" : "border-border/70 bg-card",
              )}
              aria-disabled={!a.active}
            >
              <span
                className={cn(
                  "flex h-7 w-7 items-center justify-center rounded-full text-white",
                  !a.active && "opacity-45 grayscale",
                )}
                style={{ background: a.hex }}
              >
                {a.active && <Check className="h-3.5 w-3.5" />}
              </span>
              <span className={cn("text-xs font-medium", a.active ? "text-foreground" : "text-muted-foreground")}>
                {a.name}
              </span>
              {!a.active && <span className="text-[10px] text-muted-foreground">locked</span>}
            </div>
          ))}
        </div>
        <p className="mt-3 text-[11px] text-muted-foreground">
          Your institution enforces the teal accent across all roles for visual consistency in reports and exported PDFs.
        </p>
      </SettingsCard>
    </div>
  );
}
