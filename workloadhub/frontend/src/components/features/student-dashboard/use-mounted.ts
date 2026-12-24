"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useSyncExternalStore } from "react";

// ============================================================
// useMounted — hydration-safe "we're on the client" flag.
// Returns false during SSR and the hydration pass, true after.
// Uses useSyncExternalStore so no effect/setState is needed.
// ============================================================

const emptySubscribe = () => () => {};
const getClientSnapshot = () => true;
const getServerSnapshot = () => false;

export function useMounted(): boolean {
  return useSyncExternalStore(emptySubscribe, getClientSnapshot, getServerSnapshot);
}
