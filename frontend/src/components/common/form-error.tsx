// Shared — used by several features (not tied to one of F1–F25)

/** A form's validation or server error, shown under its fields (nothing when there is no error). */
export function FormError({ error }: { error: string | null }) {
  return error ? <p className="text-xs font-medium text-danger">{error}</p> : null;
}
