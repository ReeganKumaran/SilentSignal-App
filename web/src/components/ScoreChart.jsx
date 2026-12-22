import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const INK = "#10242b", RED = "#b8201a", AMBER = "#c98500", TICK = { fontSize: 13, fill: "#44575d" };

export default function ScoreChart({ history, threshold, now }) {
  const data = history.map((p) => ({
    x: Math.round(p.t - now),
    score: p.score,
    early: p.rising ? p.score : null,
    alert: ["ALERT", "ESCALATED"].includes(p.state) ? p.score : null,
  }));
  const scored = history.filter((p) => p.score != null);
  const latest = history.at(-1)?.score;
  const label = scored.length
    ? `Discomfort score, last 5 minutes: ${latest == null ? "no signal now" : `now ${latest.toFixed(2)}`}, highest ${Math.max(...scored.map((p) => p.score)).toFixed(2)}, alert threshold ${threshold.toFixed(2)}`
    : "Discomfort score: no readings in the last 5 minutes";
  return (
    <div className="chart">
      <div className="panel-head">
        <h2>Discomfort score, last 5 min</h2>
        <div className="legend">
          <span><i style={{ background: INK }} />score</span>
          <span><i style={{ background: AMBER }} />rising</span>
          <span><i style={{ background: RED }} />alert active</span>
        </div>
      </div>
      <div className="chart-plot" role="img" aria-label={label}>
        {scored.length === 0 && <p className="chart-empty">No score in the last 5 minutes: the patient cannot be assessed.</p>}
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 14, bottom: 0, left: -22 }}>
            <CartesianGrid stroke={INK} strokeOpacity={0.1} vertical={false} />
            <XAxis dataKey="x" type="number" domain={[-300, 0]} ticks={[-300, -240, -180, -120, -60, 0]} tickLine={false} height={24}
                   tickFormatter={(v) => (v === 0 ? "now" : `${v / 60} min`)} tick={TICK} stroke={INK} strokeOpacity={0.4} />
            <YAxis domain={[0, 1]} ticks={[0, 0.5, 1]} tick={TICK} tickLine={false} axisLine={false} />
            <Tooltip formatter={(v) => (v == null ? "—" : Number(v).toFixed(2))} labelFormatter={(l) => `${l} s`}
                     contentStyle={{ fontSize: 14, border: `1px solid ${INK}`, borderRadius: 4 }} />
            <ReferenceLine y={threshold} stroke={RED} strokeDasharray="6 4"
                           label={{ value: `Alert threshold ${threshold.toFixed(2)}`, position: "insideBottomLeft", fill: RED, fontSize: 13 }} />
            <Line type="monotone" dataKey="score" name="discomfort" stroke={INK} strokeWidth={2.5} dot={false}
                  isAnimationActive={false} />
            <Line type="monotone" dataKey="early" name="early warning" stroke={AMBER} strokeWidth={4.5} dot={false}
                  isAnimationActive={false} connectNulls={false} />
            <Line type="monotone" dataKey="alert" name="alerting" stroke={RED} strokeWidth={4.5} dot={false}
                  isAnimationActive={false} connectNulls={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
