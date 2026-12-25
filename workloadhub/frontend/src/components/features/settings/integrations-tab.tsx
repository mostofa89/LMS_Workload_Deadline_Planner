"use client";

// Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CalendarSync, Info, Link2, Link2Off, Loader2, RefreshCw, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage, type CalendarConnection, type CalendarProviderInfo } from "@/lib/api";

// ============================================================
// Settings — calendar integrations.
// The server says which providers are LIVE (GET /calendar-providers):
// - live (Google, once its credentials are set): "Connect" opens Google's consent screen, which
//   returns to /settings/calendar-callback. Deadlines then go into a separate "WorkloadHub deadlines"
//   calendar in the person's Google account.
// - simulated: connecting records a connection and "syncing" exercises the same code path without
//   contacting anyone. The UI says so plainly.
// ============================================================

export function IntegrationsTab() {
  const qc = useQueryClient();
  const providers = useQuery({ queryKey: ["calendar-providers"], queryFn: api.getCalendarProviders, staleTime: 5 * 60_000 });
  const q = useQuery({ queryKey: ["calendar-connections"], queryFn: api.getCalendarConnections });
  const [redirecting, setRedirecting] = useState<string | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: ["calendar-connections"] });
  const onErr = (e: unknown) => toast.error(errorMessage(e));

  const connectSimulated = useMutation({
    mutationFn: (provider: CalendarProviderInfo["id"]) => api.connectCalendar({ provider }),
    onSuccess: () => { toast.success("Connected (simulated)"); refresh(); },
    onError: onErr,
  });
  const sync = useMutation({
    mutationFn: api.syncCalendar,
    onSuccess: (r) => {
      const counts = `${r.created} added · ${r.updated} updated · ${r.canceled} removed`;
      if (r.error) toast.error("Sync didn't finish", { description: `${r.error} (${counts})` });
      else toast.success(r.simulated ? "Sync finished (simulated)" : "Calendar is up to date", { description: counts });
      refresh();
    },
    onError: onErr,
  });
  const revoke = useMutation({ mutationFn: api.revokeCalendar, onSuccess: () => { toast.info("Disconnected"); refresh(); }, onError: onErr });

  const connect = async (p: CalendarProviderInfo) => {
    if (p.mode === "simulated") return connectSimulated.mutate(p.id);
    setRedirecting(p.id);
    try {
      const { url } = await api.startCalendarConnect(p.id);
      window.location.assign(url); // off to the provider's consent screen
    } catch (e) {
      onErr(e);
      setRedirecting(null);
    }
  };

  // The current connection for a provider: active, or needing a reconnect after an access problem.
  const current = (provider: string): CalendarConnection | undefined =>
    (q.data ?? []).find((c) => c.provider === provider && c.status !== "revoked");

  const list = providers.data ?? [];
  const anyLive = list.some((p) => p.mode === "live");

  return (
    <div className="space-y-4">
      {providers.data && (anyLive ? (
        <div role="note" className="flex items-start gap-2 rounded-lg border border-info/30 bg-info-soft px-3 py-2.5 text-xs text-foreground/80">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" />
          <span>
            Google Calendar is live: your deadlines and study blocks go into a separate calendar named “WorkloadHub deadlines” in your Google account.
            WorkloadHub can&apos;t see or change your other calendars. Providers marked “simulated” don&apos;t leave this app.
          </span>
        </div>
      ) : (
        <div role="note" className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2.5 text-xs text-foreground/80">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          Calendar providers are simulated in this build: no data leaves the system and nothing appears in your real calendar.
        </div>
      ))}
      {(q.isLoading || providers.isLoading) && <Skeleton className="h-32 w-full" />}
      {q.isError && <p className="text-sm text-danger">{errorMessage(q.error)}</p>}
      {providers.isError && <p className="text-sm text-danger">{errorMessage(providers.error)}</p>}
      {q.data && list.map((p) => {
        const c = current(p.id);
        const live = c ? !c.simulated : p.mode === "live";
        const tag = live ? "" : " (simulated)";
        const needsReconnect = c?.status === "error";
        return (
          <Card key={p.id} className="shadow-card">
            <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="flex items-center gap-2 text-sm text-foreground"><CalendarSync className="h-4 w-4 text-brand" /> {p.name}</CardTitle>
              <span className={needsReconnect ? "text-[11px] font-medium text-danger" : "text-[11px] text-muted-foreground"}>
                {needsReconnect ? "Needs reconnecting" : c ? `Connected${tag}` : "Not connected"}
              </span>
            </CardHeader>
            <CardContent className="flex flex-wrap items-center gap-2 text-xs">
              {c ? (
                <>
                  <span className={c.last_error ? "text-danger" : "text-muted-foreground"}>
                    {c.last_error ?? `Last sync: ${c.last_sync_at ? new Date(c.last_sync_at).toLocaleString() : "never"}`}
                  </span>
                  {needsReconnect ? (
                    <Button size="sm" className="ml-auto h-8 gap-1.5 bg-btn text-xs text-white hover:bg-btn-hover" disabled={redirecting !== null} onClick={() => connect(p)}>
                      {redirecting === p.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Link2 className="h-3.5 w-3.5" />} Reconnect
                    </Button>
                  ) : (
                    <Button size="sm" variant="outline" className="ml-auto h-8 gap-1.5 bg-card text-xs" disabled={sync.isPending} onClick={() => sync.mutate(c.id)}>
                      <RefreshCw className={sync.isPending && sync.variables === c.id ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} /> Sync now
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" className="h-8 gap-1.5 text-xs text-danger" disabled={revoke.isPending} onClick={() => revoke.mutate(c.id)}>
                    <Link2Off className="h-3.5 w-3.5" /> Disconnect
                  </Button>
                </>
              ) : (
                <Button size="sm" className="h-8 gap-1.5 bg-btn text-xs text-white hover:bg-btn-hover" disabled={connectSimulated.isPending || redirecting !== null} onClick={() => connect(p)}>
                  {redirecting === p.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Link2 className="h-3.5 w-3.5" />} Connect{tag}
                </Button>
              )}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
