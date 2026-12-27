import { format } from "date-fns"

/**
 * A moment sent by the API, such as `created_at`. The API sends UTC, often
 * without saying so, and `new Date()` would read such a value as local time.
 */
export function parseUtc(value: string): Date {
  const hasTimeWithoutZone = /T[\d:.]+$/.test(value)
  return new Date(hasTimeWithoutZone ? `${value}Z` : value)
}

/**
 * A calendar day, such as the start of a digest's period. Periods are UTC
 * days, so the day stays the same in every time zone.
 */
export function formatUtcDay(value: string, pattern: string): string {
  const [year, month, day] = value.slice(0, 10).split("-").map(Number)
  return format(new Date(year, month - 1, day), pattern)
}
