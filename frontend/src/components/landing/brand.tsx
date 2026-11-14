// Landing page — shared: the "WorkloadHub" wordmark used by the navbar and the footer.

export function Brand() {
  return (
    <a className="brand" href="#top" aria-label="WorkloadHub, back to top">
      <span>Workload</span>
      <span className="brand-hub">Hub</span>
      <span className="brand-dot" aria-hidden="true" />
    </a>
  );
}
