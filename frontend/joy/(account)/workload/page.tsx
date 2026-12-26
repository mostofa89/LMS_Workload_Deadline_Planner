"use client";

import { useAccount } from "../account";
import { TopStudents } from "../early-warning/top-students";

import { DistributionCard } from "./distribution";
import { HeatmapCard } from "./heatmap";

export default function Workload() {
  const { roles } = useAccount().me!;

  return (
    <div className="page">
      <h1>Workload</h1>

      <HeatmapCard title="Study hours" measure="hours" />

      <DistributionCard />

      {roles.includes("coordinator") && (
        <HeatmapCard
          title="Deadlines across courses"
          measure="deadlines"
        />
      )}

      {roles.includes("instructor") && <TopStudents />}
    </div>
  );
}
