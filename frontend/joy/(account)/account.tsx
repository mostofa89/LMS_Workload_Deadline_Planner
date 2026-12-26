"use client";

import {
  createContext,
  useContext,
  useState,
  useSyncExternalStore,
  useTransition,
} from "react";

import { useQuery } from "@tanstack/react-query";

import { api, type Login } from "./api";

// GET /auth/me
export type Profile = {
  id: string;
  timezone: string;
  full_name: string;
  roles: string[];
  capabilities: string[];
};

export const Account = createContext<{
  me: Profile | null;
  pending: Login | null;

  finish: (result: Login) => Promise<void>;

  reload: () => Promise<void>;
} | null>(null);

export function useAccount() {
  const state = useContext(Account);

  if (!state) {
    throw new Error("Account layout missing");
  }

  return state;
}

export function useData<T>(path: string) {
  return useQuery({
    queryKey: [path],
    queryFn: () => api<T>(path),
    retry: false,
  });
}

export function useTask() {
  const [busy, start] = useTransition();

  const [message, setMessage] = useState("");

  function run(job: () => Promise<unknown>) {
    setMessage("");

    start(async () => {
      try {
        const result = await job();

        if (typeof result === "string") {
          setMessage(result);
        }
      } catch (error) {
        setMessage(
          error instanceof Error
            ? error.message
            : "Request failed"
        );
      }
    });
  }

  return {
    busy,
    run,
    message,
  };
}

function subscribeToHash(onChange: () => void) {
  window.addEventListener("hashchange", onChange);

  return () =>
    window.removeEventListener("hashchange", onChange);
}

// The one-time token in an emailed link: /page#token=…
export function useLinkToken() {
  const hash = useSyncExternalStore(
    subscribeToHash,
    () => window.location.hash,
    () => ""
  );

  return new URLSearchParams(hash.slice(1)).get("token");
}

export function fields(form: HTMLFormElement) {
  const data = new FormData(form);

  return (key: string) =>
    String(data.get(key) ?? "");
}