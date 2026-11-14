"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Preferences } from "@/lib/api-remote";

/** Load the signed-in user's notification preferences, edit a local draft, and save it. */
export function usePreferencesDraft({ onSaved, onError }: { onSaved: () => void; onError: (e: Error) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["preferences"], queryFn: api.getPreferences });
  const [draft, setDraft] = useState<Preferences | null>(null);
  const save = useMutation({
    mutationFn: (p: Preferences) => api.savePreferences(p),
    onSuccess: (p) => {
      qc.setQueryData(["preferences"], p);
      setDraft(null);
      onSaved();
    },
    onError,
  });
  return { q, draft, prefs: draft ?? q.data, setDraft, save };
}
