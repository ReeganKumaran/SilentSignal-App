/** 45 -> "45 s", 120 -> "2 min", 90 -> "1 min 30 s", 7300 -> "2 h 1 min" */
export function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ""}`;
  const m = Math.floor(s / 60);
  return `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
}

export const PEOPLE = { nurse_1: "Nurse 1", nurse_2: "Nurse 2", guardian: "Guardian" };
