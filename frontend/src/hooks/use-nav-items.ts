"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import { useMemo } from "react";
import type { NavItem } from "@/lib/constants";
import { useAuth } from "@/contexts/auth-context";

/** The server's permission-driven navigation, flattened (mobile sheet, global search). */
export function useNavItems(): NavItem[] {
  const { nav } = useAuth();
  return useMemo(
    () => {
      const seen = new Set<string>();

      return nav.flatMap((g) =>
        g.items.flatMap((i) => {
          if (seen.has(i.href)) return [];
          seen.add(i.href);
          return [{ label: i.label, href: i.href, icon: i.icon, badge: i.badge as NavItem["badge"], roles: [] }];
        }),
      );
    },
    [nav],
  );
}
