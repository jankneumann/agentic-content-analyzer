import { describe, expect, it } from "vitest"

import type { ThemeQuestions } from "@/lib/api/theme-questions"
import {
  moved,
  nextOpenArticle,
  withAnswer,
  withOrder,
  withRemainingRejected,
} from "@/lib/theme-questions"

const article = (id: number, ...answers: ("yes" | null)[]) => ({
  content_id: id,
  title: `Article ${id}`,
  publication: null,
  executive_summary: "",
  structure: null,
  points: [],
  insights: [],
  questions: answers.map((answer, i) => ({
    id: id * 10 + i, theme: null, name: "Name", drawn: true, answer, answer_theme: null,
  })),
  fitting: [],
})
const data: ThemeQuestions = {
  articles: [article(1, null), article(2, "yes"), article(3, "yes", null)],
  total: 4,
  answered: 2,
  all_suggested: true,
}

describe("theme questions", () => {
  it("counts a new answer once, also when it is changed", () => {
    const once = withAnswer(data, 10, "theme", "agents")
    expect(once.answered).toBe(3)
    expect(once.articles[0].questions[0].answer_theme).toBe("agents")
    const changed = withAnswer(once, 10, "none")
    expect(changed.answered).toBe(3)
    expect(changed.articles[0].questions[0].answer_theme).toBeNull()
  })

  it("finds the next article with an open question", () => {
    expect(nextOpenArticle(data)).toBe(0)
    expect(nextOpenArticle(data, 0)).toBe(2)
    expect(nextOpenArticle(data, 2)).toBe(0)
    const done = withAnswer(withAnswer(data, 10, "yes"), 31, "yes")
    expect(nextOpenArticle(done, 0)).toBeUndefined()
  })

  const theme = (id: number, drawn: boolean) => ({
    id, theme: { slug: `t${id}`, name: `T${id}`, definition: null },
    name: null, drawn, answer: null, answer_theme: null,
  })
  const themed: ThemeQuestions = {
    articles: [{ ...article(1), questions: [theme(1, true), theme(2, false), theme(3, false)] }],
    total: 1,
    answered: 0,
    all_suggested: true,
  }

  it("keeps the order of the themes that fit", () => {
    const both = withAnswer(withAnswer(themed, 3, "yes"), 1, "yes")
    expect(both.articles[0].fitting).toEqual([3, 1])
    expect(withAnswer(both, 3, "yes").articles[0].fitting).toEqual([3, 1])
    expect(withAnswer(both, 3, "no").articles[0].fitting).toEqual([1])
    expect(withOrder(both, 1, [1, 3]).articles[0].fitting).toEqual([1, 3])
    expect(moved([1, 2, 3], 2, -1)).toEqual([1, 3, 2])
    expect(moved([1, 2, 3], 0, 1)).toEqual([2, 1, 3])
  })

  it("counts drawn questions only", () => {
    const optional = withAnswer(themed, 2, "yes")
    expect(optional.answered).toBe(0)
    const rejected = withRemainingRejected(optional, 1)
    expect(rejected.articles[0].questions.map((q) => q.answer)).toEqual(["no", "yes", "no"])
    expect(rejected.answered).toBe(1)
    expect(nextOpenArticle(rejected)).toBeUndefined()
  })
})
