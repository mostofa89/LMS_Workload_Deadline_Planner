"use client";

// Shared — used by several features (not tied to one of F1–F25)

import type { ColumnDef } from "@tanstack/react-table";

/** "Course" column: colour dot, course name and code. */
export function courseColumn<T extends { code: string; name: string; color: string }>(): ColumnDef<T, unknown> {
  return {
    accessorKey: "code",
    header: "Course",
    cell: ({ row }) => (
      <div className="flex items-center gap-2">
        <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: row.original.color }} />
        <div className="min-w-0">
          <p className="truncate text-[13px] font-medium text-foreground">{row.original.name}</p>
          <p className="text-[10px] text-muted-foreground">{row.original.code}</p>
        </div>
      </div>
    ),
  };
}
