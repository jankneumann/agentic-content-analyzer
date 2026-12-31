import { describe, expect, it } from "vitest"

import type { MatchedArticle, MatchedTheme } from "@/lib/api/theme-matches"
import { describeTheme, fittingThemes, groupMatches, withDecision } from "@/lib/theme-matches"

const theme = (slug: string, state: MatchedTheme["state"], probability: number | null = 0.5) => ({
  slug, name: slug, probability, state,
})
const article = (content_id: number, themes: MatchedTheme[] = [], state = "matched") =>
  ({
    content_id, themes, state, title: "", publication: null, summary: "", mentioned_by: [],
  }) as MatchedArticle
const ids = (articles: MatchedArticle[]) => articles.map((a) => a.content_id)

describe("theme matches", () => {
  it("sorts articles by what is left to do, newest first", () => {
    const articles = [
      article(1, [theme("a", "unsure")]),
      article(2, [theme("a", "attached")]),
      article(3, [theme("a", "accepted"), theme("b", "unsure")]),
      article(4, [theme("a", "rejected")]),
      article(5, [], "open"),
      article(6, [], "hidden"),
    ]
    const sections = groupMatches(articles, new Set([4]))
    expect(ids(sections.toCheck)).toEqual([4, 3, 1])
    expect(ids(sections.done)).toEqual([2])
    expect([sections.open, sections.hidden]).toEqual([1, 1])
  })

  it("shows a decision without changing the order, and adds a missing theme", () => {
    const before = {
      articles: [article(1, [theme("a", "attached"), theme("b", "unsure")]), article(2)],
      websites: [],
      compared: true,
    }
    const rejected = withDecision(before, 1, [theme("a", "attached")], "rejected")
    const after = withDecision(rejected, 1, [{ slug: "c", name: "c" }], "accepted")
    expect(after.articles[0].themes).toEqual([
      theme("a", "rejected"),
      theme("b", "unsure"),
      theme("c", "accepted", null),
    ])
    expect(fittingThemes(after.articles[0]).map((t) => t.slug)).toEqual(["c"])
    expect(after.articles[1]).toBe(before.articles[1])
  })

  it("says what the model thought", () => {
    expect(describeTheme(theme("a", "unsure", 0.724))).toBe("Model: 72%")
    expect(describeTheme(theme("a", "unsure", null))).toBe("The model gave no answer")
    expect(describeTheme(theme("a", "accepted", null))).toBe("Not judged by a model")
  })
})
