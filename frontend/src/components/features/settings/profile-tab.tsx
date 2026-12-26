"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { Save } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { useAuth } from "@/contexts/auth-context";
import { useSemester } from "@/hooks/use-semester";
import { api, errorMessage } from "@/lib/api";

// Available time zones
const TIMEZONES = [
  "Asia/Dhaka",
  "Asia/Kolkata",
  "Asia/Singapore",
  "Europe/London",
  "Europe/Berlin",
  "America/New_York",
  "America/Los_Angeles",
  "Australia/Sydney",
  "UTC",
];

export function ProfileTab() {
  const { user, refreshProfile } = useAuth();
  const { semester } = useSemester();

  // Profile form state
  const [name, setName] = useState(user?.name ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [timezone, setTimezone] = useState(
    user?.timezone ?? "UTC"
  );

  // Normalize input
  const trimmedName = name.trim();
  const trimmedPhone = phone.trim();

  // Full name validation
  const nameError = !trimmedName
    ? "Full name is required."
    : Array.from(trimmedName).length > 200
      ? "Full name cannot exceed 200 characters."
      : null;

  // Phone number validation
  const phoneError =
    trimmedPhone !== "" &&
    (
      trimmedPhone.length > 32 ||
      !/^\+?[0-9 ()-]{6,32}$/.test(trimmedPhone)
    )
      ? "Enter a valid phone number."
      : null;

  const hasErrors = Boolean(nameError || phoneError);

  // Save profile through the backend API
  const save = useMutation({
    mutationFn: () =>
      api.updateProfile({
        full_name: trimmedName,
        timezone,
        phone: trimmedPhone || null,
      }),

    onSuccess: async () => {
      await refreshProfile();
      toast.success("Profile updated");
    },

    onError: (e) => {
      toast.error("Couldn't save", {
        description: errorMessage(e),
      });
    },
  });

  // No profile available
  if (!user) return null;

  // Institution-managed information
  const readOnly: [string, string][] = [
    ["Email", user.email],
    ["Role", user.roleName],
    ["Department", user.department ?? "—"],
    [
      user.studentId ? "Student ID" : "Staff ID",
      user.studentId ?? user.employeeId ?? "—",
    ],
    [
      "Current term",
      semester
        ? `${semester.current} · ${semester.academicYear}`
        : "—",
    ],
  ];

  return (
    <div className="grid gap-4 lg:grid-cols-2">

      {/* Editable profile details */}
      <Card className="shadow-card">
        <CardHeader className="pb-3">
          <CardTitle className="text-sm text-foreground">
            Your details
          </CardTitle>
        </CardHeader>

        <CardContent className="space-y-3">

          {/* Full name */}
          <div className="space-y-1.5">
            <Label htmlFor="p-name" className="text-xs">
              Full name
            </Label>

            <Input
              id="p-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="bg-card text-sm"
              aria-invalid={Boolean(nameError)}
              aria-describedby={
                nameError ? "p-name-error" : undefined
              }
            />

            {nameError && (
              <p
                id="p-name-error"
                className="text-xs text-destructive"
              >
                {nameError}
              </p>
            )}
          </div>

          {/* Phone number */}
          <div className="space-y-1.5">
            <Label htmlFor="p-phone" className="text-xs">
              Phone (optional)
            </Label>

            <Input
              id="p-phone"
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+8801…"
              className="bg-card text-sm"
              aria-invalid={Boolean(phoneError)}
              aria-describedby={
                phoneError ? "p-phone-error" : undefined
              }
            />

            {phoneError && (
              <p
                id="p-phone-error"
                className="text-xs text-destructive"
              >
                {phoneError}
              </p>
            )}
          </div>

          {/* Time zone */}
          <div className="space-y-1.5">
            <Label htmlFor="p-timezone" className="text-xs">
              Time zone
            </Label>

            <Select
              value={timezone}
              onValueChange={setTimezone}
            >
              <SelectTrigger
                id="p-timezone"
                className="bg-card text-sm"
                aria-label="Time zone"
              >
                <SelectValue />
              </SelectTrigger>

              <SelectContent>
                {TIMEZONES.map((t) => (
                  <SelectItem key={t} value={t}>
                    {t}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Save profile button */}
          <Button
            size="sm"
            className="gap-1.5 bg-brand text-xs text-white"
            disabled={hasErrors || save.isPending}
            onClick={() => save.mutate()}
          >
            <Save className="h-3.5 w-3.5" />

            {save.isPending
              ? "Saving…"
              : "Save profile"}
          </Button>

        </CardContent>
      </Card>

      {/* Read-only institution information */}
      <Card className="shadow-card">
        <CardHeader className="pb-3">
          <CardTitle className="text-sm text-foreground">
            Managed by your institution
          </CardTitle>
        </CardHeader>

        <CardContent>
          <dl className="space-y-2 text-xs">
            {readOnly.map(([key, value]) => (
              <div
                key={key}
                className="flex justify-between gap-3 border-b border-border/50 pb-1.5 last:border-0"
              >
                <dt className="text-muted-foreground">
                  {key}
                </dt>

                <dd className="text-right font-medium text-foreground">
                  {value}
                </dd>
              </div>
            ))}
          </dl>
        </CardContent>
      </Card>

    </div>
  );
}