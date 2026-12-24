import type { TemperatureGap, TemperatureLog, TemperatureReading, TemperatureReview } from "../types";

export type LogEntry =
  | { kind: "reading"; at: string; key: string; reading: TemperatureReading }
  | { kind: "gap"; at: string; key: string; gap: TemperatureGap }
  | { kind: "review"; at: string; key: string; review: TemperatureReview };

/**
 * One story of a place, newest first: the readings, the time nobody read it, and what was
 * decided. A gap stands at its end, so it sits between the two readings around it.
 */
export function logEntries(log: Pick<TemperatureLog, "readings" | "gaps" | "reviews">): LogEntry[] {
  const entries: LogEntry[] = [
    ...log.readings.map((reading) => ({
      kind: "reading" as const,
      at: reading.read_at,
      key: `reading-${String(reading.id)}`,
      reading,
    })),
    ...log.gaps.map((gap) => ({ kind: "gap" as const, at: gap.end, key: `gap-${gap.start}`, gap })),
    ...log.reviews.map((review) => ({
      kind: "review" as const,
      at: review.decided_at,
      key: `review-${String(review.id)}`,
      review,
    })),
  ];
  const order = { review: 0, reading: 1, gap: 2 } as const;
  return entries.sort((a, b) => Date.parse(b.at) - Date.parse(a.at) || order[a.kind] - order[b.kind]);
}
