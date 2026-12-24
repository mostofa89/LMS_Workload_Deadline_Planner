// Shared — used by several features (not tied to one of F1–F25)

/** Small bordered tile: a big value over a short label. */
export function StatTile({ value, label }: { value: React.ReactNode; label: string }) {
  return (
    <div className="rounded-lg border border-border/60 bg-muted/30 p-3 text-center">
      <p className="text-lg font-semibold tracking-tight text-foreground">{value}</p>
      <p className="mt-0.5 text-[11px] leading-tight text-muted-foreground">{label}</p>
    </div>
  );
}
