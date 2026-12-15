/** Landmark-only preview: dots on a blank canvas. The camera image is never sent or shown. */
export default function FaceMesh({ points, simulate, devices }) {
  const cam = devices?.camera;
  return (
    <div className="mesh">
      <svg viewBox="0 0 640 480" preserveAspectRatio="xMidYMid meet">
        <rect width="640" height="480" fill="#EAE7DF" />
        {points && points.length > 0 ? (
          points.map(([x, y], i) => <circle key={i} cx={x * 640} cy={y * 480} r="2.2" fill="#161614" />)
        ) : (
          <text x="320" y="245" textAnchor="middle" className="mesh-empty">
            {simulate ? "SIMULATED PATIENT · NO CAMERA" : cam === "unavailable" ? "CAMERA UNAVAILABLE"
              : cam === "no frames" ? "CAMERA SENDS NO PICTURES (LID CLOSED?)" : "NO FACE IN VIEW"}
          </text>
        )}
      </svg>
      <div className="mesh-caption label">FACE MESH · LANDMARKS ONLY · NO VIDEO STORED</div>
    </div>
  );
}
