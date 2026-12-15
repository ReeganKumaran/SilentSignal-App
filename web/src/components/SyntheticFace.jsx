function curve(start, control, end, count) {
  return Array.from({ length: count }, (_, i) => {
    const t = i / (count - 1);
    const u = 1 - t;
    return [
      u * u * start[0] + 2 * u * t * control[0] + t * t * end[0],
      u * u * start[1] + 2 * u * t * control[1] + t * t * end[1],
    ];
  });
}

function oval(x, y, width, height, count) {
  return Array.from({ length: count }, (_, i) => {
    const angle = 2 * Math.PI * i / count;
    return [x + width * Math.cos(angle), y + height * Math.sin(angle)];
  });
}

const faceAnchors = [
  [214, 116], [249, 99], [307, 84], [365, 98], [414, 114], [443, 154],
  [455, 204], [185, 197], [193, 253], [446, 265], [414, 350], [237, 350],
  [211, 228], [222, 259], [246, 246], [260, 268], [278, 255], [238, 289],
  [263, 325], [281, 347], [298, 369], [315, 389], [338, 380], [355, 359],
  [380, 337], [400, 293], [371, 265], [391, 252], [414, 264], [427, 226],
];

/** Scripted demo only: a dot face drawn from synthetic feature numbers, never from a camera. */
export default function SyntheticFace({ expression, raw }) {
  const brow = raw?.brow_down ?? 0;
  const squint = raw?.eye_squint ?? 0;
  const nose = raw?.nose_upper_lip ?? 0;
  const eyeHeight = Math.max(2, 13 - squint * 16);
  const innerBrow = 175 + brow * 24;
  const mouthShapes = {
    Neutral: [35, 304, 302, 312],
    Smile: [51, 294, 324, 350],
    Speaking: [32, 295, 276, 332],
    "Mild frown": [40, 310, 285, 305],
    Frown: [44, 315, 277, 305],
    "Tearful frown": [43, 315, 273, 307],
    Grimace: [54, 314, 266, 302],
    "Eyes squeezed": [34, 299, 266, 361],
  };
  const [halfWidth, corner, upper, lower] = mouthShapes[expression] ?? mouthShapes.Neutral;
  const leftLip = [320 - halfWidth, corner];
  const rightLip = [320 + halfWidth, corner];
  const points = [
    ...faceAnchors,
    ...curve([216, 177], [244, 158 - brow * 10], [286, innerBrow], 7),
    ...curve([354, innerBrow], [396, 158 - brow * 10], [424, 177], 7),
    ...oval(253, 215, 23, eyeHeight, 10),
    ...oval(387, 215, 23, eyeHeight, 10),
    ...curve([321, 219], [314, 247], [306 - nose * 8, 264], 5),
    ...curve([306 - nose * 8, 264], [320, 272], [334 + nose * 8, 264], 7).slice(1),
    ...curve(leftLip, [320, upper], rightLip, 11),
    ...curve(leftLip, [320, lower], rightLip, 11).slice(1, -1),
  ];
  return (
    <g fill="#e6f4f2">
      {points.map(([x, y], i) => {
        // Keep the sparse pattern stable across frames while features move.
        const dx = ((i * 13 + 3) % 11) - 5;
        const dy = ((i * 17 + 5) % 13) - 6;
        return <circle key={i} cx={320 + (x - 320 + dx) * .63}
                       cy={251 + (y - 236 + dy) * .59} r={i % 7 === 0 ? 2.5 : 2.1} />;
      })}
    </g>
  );
}
