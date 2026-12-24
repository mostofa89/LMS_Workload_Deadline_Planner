"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { Search, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

// ============================================================
// The one search box used by every list: icon, input and a clear
// button. Matching lives in src/lib/search.ts.
// ============================================================

const SIZES = {
  sm: { input: "h-8 text-xs pl-8", icon: "left-2.5 h-3.5 w-3.5" },
  md: { input: "h-9 text-xs pl-8", icon: "left-2.5 h-3.5 w-3.5" },
  lg: { input: "h-9 text-sm pl-9", icon: "left-3 h-4 w-4" },
} as const;

export function SearchInput({
  value, onChange, placeholder = "Search…", label, size = "md", className, inputClassName,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  /** Accessible name; defaults to the placeholder. */
  label?: string;
  size?: keyof typeof SIZES;
  className?: string;
  inputClassName?: string;
}) {
  const s = SIZES[size];
  return (
    <div className={cn("relative", className)}>
      <Search className={cn("pointer-events-none absolute top-1/2 -translate-y-1/2 text-muted-foreground", s.icon)} />
      <Input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Escape" && value) { e.preventDefault(); onChange(""); } }}
        placeholder={placeholder}
        aria-label={label ?? placeholder.replace(/…$/, "")}
        className={cn("bg-card pr-8 [&::-webkit-search-cancel-button]:hidden", s.input, inputClassName)}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className="absolute right-1.5 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}
