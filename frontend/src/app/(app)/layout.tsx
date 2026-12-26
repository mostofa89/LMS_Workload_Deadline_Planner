"use client";

import { useState } from "react";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/contexts/auth-context";
import { AppShell } from "@/components/layout/app-shell";

// A change of account or effective role retires both cached data and unsaved drafts.
// Outstanding mutations can only update the client that started them.
function SessionShell({ children }: { children: React.ReactNode }) {
  const parent = useQueryClient();
  const [client] = useState(() => new QueryClient({ defaultOptions: parent.getDefaultOptions() }));
  return <QueryClientProvider client={client}><AppShell>{children}</AppShell></QueryClientProvider>;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  return <SessionShell key={JSON.stringify([user?.id, user?.role])}>{children}</SessionShell>;
}
