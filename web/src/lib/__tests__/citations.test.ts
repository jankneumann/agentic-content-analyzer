import { describe, expect, it } from "vitest"

import {
  digestArticleIds,
  findCitingSections,
  splitCitedText,
} from "@/lib/citations"
import type { DigestDetail, DigestSection } from "@/types"

const known = new Set([18, 23])
const text = (value: string) => ({ kind: "text", text: value })
const citation = (contentId: number) => ({ kind: "citation", contentId })

describe("splitCitedText", () => {
  it.each([
    ["A [18][23].", [text("A "), citation(18), citation(23), text(".")]],
    ["A [18, 23]", [text("A "), citation(18), citation(23)]],
    ["Plan for [2025]", [text("Plan for [2025]")]],
    ["No links", [text("No links")]],
    ["", []],
  ])("splits %j", (input, expected) => {
    expect(splitCitedText(input, known)).toEqual(expected)
  })

  it.each([
    ["See https://a.org/x.", "https://a.org/x", "."],
    ["(https://a.org/x), then", "https://a.org/x", "), then"],
    ["https://a.org/x_(y) z", "https://a.org/x_(y)", " z"],
  ])("finds the address in %j", (input, url, rest) => {
    const parts = splitCitedText(input, new Set())
    expect(parts).toContainEqual({ kind: "url", url })
    expect(parts.at(-1)).toEqual(text(rest))
  })
})

it("keeps a citation right after an address", () => {
  expect(splitCitedText("https://a.org/x[18]", known)).toEqual([
    { kind: "url", url: "https://a.org/x" },
    citation(18),
  ])
})

describe("findCitingSections", () => {
  const section = (title: string, summary: string, details: string[] = []) =>
    ({ title, summary, details, themes: [] }) satisfies DigestSection
  const digest = {
    strategic_insights: [
      section("Agents", "x [18]", ["again [18]"]),
      section("Costs", "none"),
    ],
    technical_developments: [section("Tools", "x", ["y [18][23]"])],
    emerging_trends: [],
    sources: [{ title: "a", publication: null, date: "", content_id: 18 }],
    source_content_ids: [23],
  } as unknown as DigestDetail

  it("knows articles from both the source list and the ID list", () => {
    expect(digestArticleIds(digest)).toEqual(known)
  })

  it("lists each citing section once, in reading order", () => {
    const citedBy = findCitingSections(digest, known)
    expect(citedBy.get(18)?.map((s) => [s.groupLabel, s.index])).toEqual([
      ["Strategic", 0],
      ["Technical", 0],
    ])
    expect(citedBy.get(23)?.map((s) => s.title)).toEqual(["Tools"])
  })
})
