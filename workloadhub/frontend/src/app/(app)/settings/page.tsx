"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Bell, CalendarDays, Palette, Settings2, ShieldCheck, UserRound, UsersRound, type LucideIcon } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { ProfileTab } from "@/components/features/settings/profile-tab";
import { NotificationsTab } from "@/components/features/settings/notifications-tab";
import { IntegrationsTab } from "@/components/features/settings/integrations-tab";
import { AppearanceTab } from "@/components/features/settings/appearance-tab";
import { SecurityTab } from "@/components/features/settings/security-tab";
import { FamilyAccessTab } from "@/components/features/settings/family-access-tab";
import { useAuth } from "@/contexts/auth-context";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// W2-C — Settings (/settings): tab strip driven by ?tab= so
// tabs are deep-linkable (e.g. /settings?tab=security).
// ============================================================

const TABS: { value: string; label: string; icon: LucideIcon }[] = [
  { value: "profile", label: "Profile", icon: UserRound },
  { value: "notifications", label: "Notifications", icon: Bell },
  { value: "integrations", label: "Calendar Integrations", icon: CalendarDays },
  { value: "appearance", label: "Appearance", icon: Palette },
  { value: "security", label: "Security", icon: ShieldCheck },
];

function SettingsTabs() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  // Family access (parent invites) is a Settings tab for students and guardians.
  const tabs =
    user && (user.role === "student" || user.role === "parent")
      ? [...TABS, { value: "family", label: "Family access", icon: UsersRound }]
      : TABS;
  const requested = searchParams.get("tab") ?? "profile";
  const active = tabs.some((t) => t.value === requested) ? requested : "profile";

  return (
    <Tabs
      value={active}
      onValueChange={(v) => router.replace(`/settings?tab=${v}`, { scroll: false })}
      className="gap-5"
    >
      <TabsList
        className="h-auto w-full justify-start gap-1 overflow-x-auto rounded-xl bg-muted/60 p-1.5 scroll-slim sm:w-fit sm:justify-center"
        aria-label="Settings sections"
      >
        {tabs.map((t) => (
          <TabsTrigger
            key={t.value}
            value={t.value}
            className={cn(
              "gap-1.5 whitespace-nowrap px-3 py-1.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm",
            )}
          >
            <t.icon className="h-3.5 w-3.5" />
            {t.label}
          </TabsTrigger>
        ))}
      </TabsList>

      <TabsContent value="profile" className="outline-none">
        <ProfileTab />
      </TabsContent>
      <TabsContent value="notifications" className="outline-none">
        <NotificationsTab />
      </TabsContent>
      <TabsContent value="integrations" className="outline-none">
        <IntegrationsTab />
      </TabsContent>
      <TabsContent value="appearance" className="outline-none">
        <AppearanceTab />
      </TabsContent>
      <TabsContent value="security" className="outline-none">
        <SecurityTab />
      </TabsContent>
      {user && (user.role === "student" || user.role === "parent") && (
        <TabsContent value="family" className="outline-none">
          <FamilyAccessTab />
        </TabsContent>
      )}
    </Tabs>
  );
}

function SettingsFallback() {
  return (
    <div className="space-y-4" aria-busy="true">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-10 w-full max-w-xl rounded-xl" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-72 rounded-xl" />
        <Skeleton className="h-72 rounded-xl" />
      </div>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <FadeIn className="space-y-5">
      <PageHeader
        title="Settings"
        subtitle="Personal preferences, integrations and account security"
        actions={
          <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-soft px-3 py-1.5 text-xs font-medium text-brand">
            <Settings2 className="h-3.5 w-3.5" /> Saved to your account
          </span>
        }
      />
      <Suspense fallback={<SettingsFallback />}>
        <SettingsTabs />
      </Suspense>
    </FadeIn>
  );
}
