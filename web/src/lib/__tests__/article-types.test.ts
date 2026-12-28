import { describe, expect, it, vi } from "vitest"

import { describeErrors, describePublication, recognizeAll } from "@/lib/article-types"

describe("article types", () => {
  it("describes a publication", () => {
    const row = {
      publication: "Daily", always: null, articles: 6,
      types: { aggregator: 3, mixed: 1, single: 1 }, checked: 2, wrong: 1,
    }
    expect(describePublication(row)).toBe(
      "1 single article, 3 collections, 1 with both, 1 open; 2 checked, 1 wrong"
    )
  })

  it("repeats until nothing is open", async () => {
    const left = [30, 6, 0]
    const next = vi.fn(async () => ({
      recognized: 24, failed: 0, open: left.shift()!, error: null,
    }))
    const seen: number[] = []
    await recognizeAll(next, (open) => seen.push(open))
    expect(seen).toEqual([30, 6, 0])
  })

  it("starts over only once", async () => {
    const left = [6, 0]
    const next = vi.fn(async (_again: boolean) => ({
      recognized: 24, failed: 0, open: left.shift()!, error: null,
    }))
    await recognizeAll(next, () => {}, true)
    expect(next.mock.calls).toEqual([[true], [false]])
  })

  it("counts errors apart", () => {
    const none = { checked: 0, wrong: 0 }
    expect(describeErrors({ sure: none, unsure: none })).toBe("")
    expect(describeErrors({ sure: { checked: 4, wrong: 0 }, unsure: { checked: 9, wrong: 3 } })).toBe(
      "The model was wrong on 3 of 9 it was unsure about, and on 0 of 4 it was sure about."
    )
  })

  it("stops when a round brings nothing new", async () => {
    const next = vi.fn(async () => ({ recognized: 0, failed: 2, open: 2, error: "down" }))
    expect((await recognizeAll(next, () => {})).error).toBe("down")
    expect(next).toHaveBeenCalledTimes(1)
  })
})
