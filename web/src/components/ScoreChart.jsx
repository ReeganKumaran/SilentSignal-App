import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export default function ScoreChart({ history, threshold, now }) {
  const data = history.map((p) => ({
    x: Math.round(p.t - now),
    score: p.score,
    early: p.rising ? p.score : null,
    alert: ["ALERT", "ESCALATED"].includes(p.state) ? p.score : null,
  }));
  return (
    <div className="chart">
      <ResponsiveContainer width="100%" height={230}>
        <LineChart data={data} margin={{ top: 12, right: 16, bottom: 4, left: -16 }}>
          <CartesianGrid stroke="#161614" strokeOpacity={0.07} vertical={false} />
          <XAxis dataKey="x" type="number" domain={[-300, 0]} ticks={[-300, -240, -180, -120, -60, 0]}
                 tickFormatter={(v) => (v === 0 ? "now" : `${v / 60}m`)} tick={{ fontSize: 11, fontFamily: "var(--mono)" }}
                 stroke="#161614" strokeOpacity={0.3} />
          <YAxis domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tick={{ fontSize: 11, fontFamily: "var(--mono)" }}
                 stroke="#161614" strokeOpacity={0.3} />
          <Tooltip formatter={(v) => (v == null ? "—" : Number(v).toFixed(2))} labelFormatter={(l) => `${l}s`}
                   contentStyle={{ fontFamily: "var(--mono)", fontSize: 12, border: "1px solid #161614", borderRadius: 0 }} />
          <ReferenceLine y={threshold} stroke="#FF4D1F" strokeDasharray="6 4"
                         label={{ value: "ALERT THRESHOLD", position: "insideTopLeft", fill: "#FF4D1F", fontSize: 10,
                                  fontFamily: "var(--mono)" }} />
          <Line type="monotone" dataKey="score" name="discomfort" stroke="#161614" strokeWidth={2} dot={false}
                isAnimationActive={false} />
          <Line type="monotone" dataKey="early" name="early warning" stroke="#E8A317" strokeWidth={4} dot={false}
                isAnimationActive={false} connectNulls={false} />
          <Line type="monotone" dataKey="alert" name="alerting" stroke="#FF4D1F" strokeWidth={4} dot={false}
                isAnimationActive={false} connectNulls={false} />
        </LineChart>
      </ResponsiveContainer>
      <div className="legend mono">
        <span><i style={{ background: "#161614" }} />discomfort score</span>
        <span><i style={{ background: "#E8A317" }} />early warning (rising)</span>
        <span><i style={{ background: "#FF4D1F" }} />alert active</span>
      </div>
    </div>
  );
}
