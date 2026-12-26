"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { usePathname } from "next/navigation";
import { StatusPage } from "@/components/common/status-page";
import { useAuth } from "@/contexts/auth-context";
import { roleDefinition } from "@/lib/constants";

// 404 for any address that doesn't exist.
export default function NotFound() {
  const pathname = usePathname();
  const { user, loading } = useAuth();
  return <StatusPage code={404} path={pathname} homeHref={user ? roleDefinition(user.role).homeRoute : undefined} pending={loading} fullScreen />;
}
