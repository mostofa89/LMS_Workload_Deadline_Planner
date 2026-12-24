"use client";

// Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]

import { Suspense } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useOAuthCallback, CallbackStatus } from "@/components/common/oauth-callback";

// ============================================================
// Where Google sends the browser back after its calendar consent screen
// (/settings/calendar-callback?code=…&state=…). The code and state go to the server, which checks
// them against the signed-in user's connection attempt, stores the grant and creates the
// "WorkloadHub deadlines" calendar. A first sync then runs straight away.
// ============================================================

const BACK = "/settings?tab=integrations";

function Callback() {
  const router = useRouter();
  const qc = useQueryClient();

  const error = useOAuthCallback(
    {
      denied: "Google Calendar access wasn't granted, so nothing was connected.",
      missing: "Google didn't return a connection code. Start again from Settings.",
      failed: "Google Calendar couldn't be connected.",
    },
    async (code, state) => {
      const conn = await api.connectCalendar({ provider: "google", code, state });
      const first = await api.syncCalendar(conn.id);
      void qc.invalidateQueries({ queryKey: ["calendar-connections"] });
      if (first.error) toast.warning("Google Calendar connected, but the first sync didn't finish", { description: first.error });
      else toast.success("Google Calendar connected", { description: `${first.created} deadline${first.created === 1 ? "" : "s"} added to “WorkloadHub deadlines”.` });
      router.replace(BACK);
    },
  );

  return (
    <CallbackStatus
      error={error}
      className="flex min-h-[50vh] items-center justify-center"
      errorTitle="Calendar not connected"
      backHref={BACK}
      backLabel="Back to calendar settings"
      busyTitle="Connecting Google Calendar…"
      busyHint="Creating your WorkloadHub calendar and adding your deadlines."
    />
  );
}

export default function CalendarCallbackPage() {
  return (
    <Suspense fallback={null}>
      <Callback />
    </Suspense>
  );
}
