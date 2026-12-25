// Landing page — shared: the WorkloadHub mark (ink tile + lowercase wordmark, as on the sign-in screens),
// used by the navbar and the footer.

import { GraduationCap } from "lucide-react";

export function Brand() {
  return (
    <a className="brand" href="#top" aria-label="WorkloadHub, back to top">
      <span className="brand-mark" aria-hidden="true">
        <GraduationCap strokeWidth={2.3} />
      </span>
      <span className="brand-word">
        workloadhub<span className="brand-dot">.</span>
      </span>
    </a>
  );
}
