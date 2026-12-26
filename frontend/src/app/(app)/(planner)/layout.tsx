"use client";

import { usePathname } from "next/navigation";
import { Account, useData, type Profile } from "../../../../joy/(account)/account";
import { pagesFor } from "../../../../joy/(account)/pages";
import { StatusPage } from "../../../../joy/(account)/_components/status-page";
import "../../../../joy/(account)/planner.css";

export default function PlannerLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const profile = useData<Profile>("/auth/me");
  if (profile.isError) return <StatusPage code={503} />;
  if (!profile.data) return <p>Loading account…</p>;
  if (!pagesFor(profile.data).some(([url]) => path === url)) return <StatusPage code={403} />;

  return (
    <Account.Provider value={{
      me: profile.data,
      pending: null,
      reload: async () => { await profile.refetch(); },
      finish: async () => { window.location.replace("/login"); },
    }}>
      <div className="lms rounded-xl p-4">{children}</div>
    </Account.Provider>
  );
}
