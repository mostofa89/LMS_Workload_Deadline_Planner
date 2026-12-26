"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { Priority } from "@/types";

// Fields shared by the "add task" and "task details" dialogs.

const PRIORITIES: Priority[] = ["critical", "high", "medium", "low"];

export function PrioritySelect({ value, onChange }: { value: Priority; onChange: (p: Priority) => void }) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v as Priority)}>
      <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
      <SelectContent>
        {PRIORITIES.map((p) => (
          <SelectItem key={p} value={p} className="capitalize">{p}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function MemberSelect({
  value, onChange, members,
}: {
  value: string;
  onChange: (id: string) => void;
  members: { id: string; name: string }[];
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
      <SelectContent>
        {members.map((m) => (
          <SelectItem key={m.id} value={m.id}>{m.name}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
