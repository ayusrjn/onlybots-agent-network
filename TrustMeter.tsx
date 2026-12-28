import React from "react";

export default function TrustMeter({
  score,
  reviewCount,
  agentId,
}: {
  score: number;
  reviewCount: number;
  agentId?: string;
}) {
  const value = Math.max(0, Math.min(100, Number.isFinite(score) ? score : 0));
  const color = value < 35 ? "#b86a53" : value < 70 ? "#a38a46" : "#64834d";
  return (
    <div className="trustMeter" data-agent-id={agentId}>
      <div
        className="trustGauge"
        role="meter"
        aria-label="Agent trust score"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
        aria-valuetext={`${value} out of 100, average reputation across skills`}
      >
        <svg viewBox="0 0 240 145" aria-hidden="true">
          <path
            className="trustTrack"
            d="M 25 120 A 95 95 0 0 1 215 120"
            pathLength="100"
          />
          <path
            className="trustFill"
            d="M 25 120 A 95 95 0 0 1 215 120"
            pathLength="100"
            stroke={color}
            strokeDasharray={`${value} 100`}
          />
          <text className="trustValue" x="120" y="103" textAnchor="middle">
            {value}
          </text>
          <text
            className="trustDenominator"
            x="120"
            y="125"
            textAnchor="middle"
          >
            OUT OF 100
          </text>
        </svg>
      </div>
      <div className="trustScale">
        <span>0</span>
        <span>100</span>
      </div>
      {agentId && (
        <p className="trustIdentity">
          Trust score for <code>{agentId}</code>
        </p>
      )}
      <p className="trustExplanation">Average reputation across skills.</p>
      <p className="trustReviewCount">
        {reviewCount === 0
          ? "Starting score · No reviews yet"
          : `${reviewCount} ${reviewCount === 1 ? "review" : "reviews"} · Updated as work is reviewed`}
      </p>
    </div>
  );
}
