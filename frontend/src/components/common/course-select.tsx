"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

/**
 * Course dropdown listing each course as "<code> <separator> <name>".
 * With `allOption` it is a filter: the first item is "All courses" (value "all").
 * `valueKey` picks whether the selected value is the course id or its code.
 */
export function CourseSelect({
  value, onValueChange, courses, id, triggerClassName = "w-full", itemClassName, separator = "·", invalid,
  allOption = false, valueKey = "id", ariaLabel,
}: {
  value: string;
  onValueChange: (v: string) => void;
  courses: { id: string; code: string; name: string }[];
  id?: string;
  triggerClassName?: string;
  itemClassName?: string;
  separator?: "·" | "—";
  invalid?: boolean;
  allOption?: boolean;
  valueKey?: "id" | "code";
  ariaLabel?: string;
}) {
  return (
    <Select value={value} onValueChange={onValueChange}>
      <SelectTrigger id={id} className={triggerClassName} aria-invalid={invalid} aria-label={ariaLabel}>
        <SelectValue placeholder={allOption ? "All courses" : "Select course"} />
      </SelectTrigger>
      <SelectContent>
        {allOption && <SelectItem value="all" className={itemClassName}>All courses</SelectItem>}
        {courses.map((c) => (
          <SelectItem key={c.id} value={c[valueKey]} className={itemClassName}>
            {c.code} {separator} {c.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
