import { afterEach, beforeEach, describe, expect, it } from "vitest"

import { formatUtcDay, parseUtc } from "../dates"

describe.each(["America/New_York", "UTC", "Asia/Tokyo"])("in %s", (zone) => {
  const originalZone = process.env.TZ
  beforeEach(() => {
    process.env.TZ = zone
  })
  afterEach(() => {
    if (originalZone === undefined) delete process.env.TZ
    else process.env.TZ = originalZone
  })

  it.each([
    "2026-12-26T20:35:00",
    "2026-12-26T20:35:00.000000",
    "2026-12-26T20:35:00Z",
    "2026-12-26T20:35:00+00:00",
    "2026-12-26T15:35:00-05:00",
  ])("reads %s as the same moment", (value) => {
    expect(parseUtc(value).toISOString()).toBe("2026-12-26T20:35:00.000Z")
  })

  it.each(["2026-12-24", "2026-12-24T00:00:00", "2026-12-24T23:59:59Z"])(
    "keeps the day of %s",
    (value) => {
      expect(formatUtcDay(value, "MMM d, yyyy")).toBe("Dec 24, 2026")
    }
  )
})
