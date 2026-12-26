"use client";

import {
  useEffect,
  useId,
  useRef,
  type ReactNode,
} from "react";

/** What to show while a query has no data yet. */
export function QueryState({
  query,
}: {
  query: { error: Error | null; refetch: () => unknown };
}) {
  if (!query.error) {
    return (
      <p className="muted" role="status">
        Loading…
      </p>
    );
  }

  return (
    <div className="stack">
      <p role="alert">{query.error.message}</p>

      <button
        type="button"
        className="secondary small"
        onClick={() => query.refetch()}
      >
        Try again
      </button>
    </div>
  );
}

/** Closes with Escape or its Close button. Content can close it with closeDialog(). */
export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  const heading = useId();

  useEffect(() => {
    if (!ref.current?.open) {
      ref.current?.showModal();
    }
  }, []);

  return (
    <dialog
      ref={ref}
      className="dialog"
      aria-labelledby={heading}
      onClose={onClose}
    >
      <div className="card-head">
        <h2 id={heading}>{title}</h2>

        <button
          type="button"
          className="secondary small"
          onClick={(e) => closeDialog(e.currentTarget)}
        >
          Close
        </button>
      </div>

      {children}
    </dialog>
  );
}

/** Closing natively returns the focus to whatever opened the dialog. */
export const closeDialog = (inside: HTMLElement) =>
  inside.closest("dialog")?.close();

export type Slice = {
  label: string;
  value: number;
  color: string;
};

/** The legend carries every name and figure, so the colors are never the only key. */
/** Path along the ring, from and to given in percent. */
function arcPath(from: number, to: number) {
  const point = (percent: number) => {
    const angle = (percent / 50 - 0.5) * Math.PI;

    return `${60 + 48 * Math.cos(angle)} ${60 + 48 * Math.sin(angle)}`;
  };

  return `M ${point(from)} A 48 48 0 ${to - from > 50 ? 1 : 0} 1 ${point(to)}`;
}

export function Donut({
  slices,
  total,
  caption,
  unit = "",
}: {
  slices: Slice[];
  total: string;
  caption: string;
  unit?: string;
}) {
  const shown = slices.filter((slice) => slice.value > 0);

  const sum = shown.reduce((n, slice) => n + slice.value, 0);

  const gap = shown.length > 1 ? 0.6 : 0;

  const arcs = shown.map((slice, index) => ({
    ...slice,
    share: (slice.value / sum) * 100,
    start:
      (shown
        .slice(0, index)
        .reduce((n, before) => n + before.value, 0) /
        sum) *
      100,
  }));

  return (
    <div className="donut">
      <svg
        viewBox="0 0 120 120"
        role="img"
        aria-label={`${total} ${caption}`}
      >
        {arcs.map((arc) => (
          <path
            key={arc.label}
            d={arcPath(
              arc.start,
              arc.start +
                Math.min(Math.max(arc.share - gap, 0.3), 99.99)
            )}
            fill="none"
            stroke={arc.color}
            strokeWidth="16"
          >
            <title>
              {`${arc.label}: ${arc.value}${unit} (${Math.round(arc.share)}%)`}
            </title>
          </path>
        ))}

        <text x="60" y="60" className="donut-total">
          {total}
        </text>

        <text x="60" y="74" className="donut-caption">
          {caption}
        </text>
      </svg>

      <ul className="legend">
        {slices.map((slice) => (
          <li key={slice.label}>
            <i style={{ background: slice.color }} />

            <span>{slice.label}</span>

            <b>
              {slice.value}
              {unit}
            </b>

            <small>
              {sum
                ? Math.round((slice.value / sum) * 100)
                : 0}
              %
            </small>
          </li>
        ))}
      </ul>
    </div>
  );
}
