"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { cn } from "@/lib/utils";
import { FadeIn } from "@/components/common/fade-in";

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  description?: string;
  actions?: React.ReactNode;
  className?: string;
}

export function PageHeader({ title, subtitle, actions, className }: PageHeaderProps) {
  return (
    <FadeIn className={cn("flex flex-wrap items-start justify-between gap-3 pb-1", className)}>
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-foreground">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </FadeIn>
  );
}

export function SectionTitle({
  title, description, actions, className, titleClassName = "text-[15px]",
}: PageHeaderProps & { titleClassName?: string }) {
  return (
    <div className={cn("mb-3 flex flex-wrap items-center justify-between gap-2", className)}>
      <div>
        <h2 className={cn("font-semibold text-foreground", titleClassName)}>{title}</h2>
        {description && <p className="text-xs text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-1.5">{actions}</div>}
    </div>
  );
}
