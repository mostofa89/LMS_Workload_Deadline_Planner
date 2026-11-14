"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { Area, AreaChart, ResponsiveContainer } from "recharts";
import { cn } from "@/lib/utils";

// ============================================================
// MiniSparkline — tiny axis-free area chart used inside KPI
// cards and the navy performance panel.
// ============================================================

export function MiniSparkline({
  data,
  color,
  height = 36,
  className,
}: {
  data: { x: number; y: number }[];
  color: string;
  height?: number;
  className?: string;
}) {
  const gradientId = `spark-${color.replace("#", "")}`;
  return (
    <div className={cn("w-full", className)} style={{ height }} aria-hidden="true">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.35} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <Area
            type="monotone"
            dataKey="y"
            stroke={color}
            strokeWidth={1.5}
            fill={`url(#${gradientId})`}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
