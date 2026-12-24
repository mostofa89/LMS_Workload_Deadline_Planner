// Landing page — shared: the centred eyebrow + heading + lede that opens most sections.

export function SectionHead({
  eyebrow,
  titleId,
  title,
  lede,
}: {
  eyebrow: string;
  titleId: string;
  title: string;
  lede: string;
}) {
  return (
    <div className="sec-head reveal">
      <span className="eyebrow">{eyebrow}</span>
      <h2 className="h2" id={titleId}>
        {title}
      </h2>
      <p className="lede">{lede}</p>
    </div>
  );
}
