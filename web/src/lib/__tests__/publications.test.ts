import { describe, expect, it } from "vitest"

import type { Publication } from "@/lib/api/publications"
import { describeExample, describeFit, groupPublications } from "@/lib/publications"

const row = (publication: string, values: Partial<Publication> = {}): Publication => ({
  publication, labels: [], rule: null, reason: null, suggestion: null,
  articles: 4, judged: 4, relevant: 4, not_english: 0, examples: [], ...values,
})

describe("publications", () => {
  it("sorts them by what is left to do", () => {
    const sections = groupPublications([
      row("fits", { suggestion: "keep" }),
      row("open", { judged: 0, relevant: 0 }),
      row("mixed", { suggestion: "check", relevant: 2 }),
      row("off", { suggestion: "reject", relevant: 0 }),
      row("german", { judged: 0, relevant: 0, not_english: 4 }),
      row("done", { suggestion: "reject", rule: "reject", reason: "unrelated" }),
    ])
    const names = Object.values(sections).map((rows) => rows.map((r: Publication) => r.publication))
    expect(names).toEqual([["off", "mixed"], ["fits", "open"], ["german"], ["done"]])
  })

  it("describes them", () => {
    expect(describeFit(row("a", { articles: 7, relevant: 1, not_english: 2 }))).toBe(
      "1 of 4 articles fit your themes, 2 not in English, 1 not checked"
    )
    expect(describeFit(row("a", { articles: 0, judged: 0 }))).toBe("No articles in this period")
    const example = { content_id: 1, title: "t", english: true, relevance: 0.91, area: "Models" }
    expect(describeExample(example)).toBe("Models, 91%")
    expect(describeExample({ ...example, relevance: 0.04, area: null })).toBe("None of your themes, 4% at most")
    expect(describeExample({ ...example, english: false })).toBe("Not in English")
  })
})
