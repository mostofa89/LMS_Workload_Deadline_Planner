import type { Warning } from "./warnings";

const METHOD = {
  xgboost_policy: "Model",
  xgboost_outcomes: "Model",
  rules: "Rules",
  unscored: "",
};

export const levelOf = (student: Warning) =>
  student.level ?? "Unscored";

export function Level({ student }: { student: Warning }) {
  return (
    <span className="badge" data-level={levelOf(student)}>
      {levelOf(student)}
    </span>
  );
}

export function ScoreBar({ student }: { student: Warning }) {
  if (student.score === null) {
    return <span className="muted">Not enough data</span>;
  }

  return (
    <span className="score" data-level={student.level}>
      <b>{student.score}</b>

      <i>
        <i style={{ width: student.score + "%" }} />
      </i>

      <span className="chip">
        {METHOD[student.scoring_method]}
      </span>
    </span>
  );
}

/** Score bar whose reasons show on hover or focus. */
export function Score({ student }: { student: Warning }) {
  if (student.score === null) {
    return <ScoreBar student={student} />;
  }

  return (
    <span className="tip" tabIndex={0}>
      <ScoreBar student={student} />

      <span className="tip-body" role="note">
        {student.reasons.length
          ? student.reasons.map((reason) => (
              <span key={reason.signal}>
                {reason.explanation}
              </span>
            ))
          : "No warning signs in the recorded data."}
      </span>
    </span>
  );
}
