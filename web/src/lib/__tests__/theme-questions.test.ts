import { describe, expect, it } from "vitest"

import type { ThemeQuestions } from "@/lib/api/theme-questions"
import { nextOpenArticle, withAnswer } from "@/lib/theme-questions"

const article = (id: number, ...answers: ("yes" | null)[]) => ({
  content_id: id,
  title: `Article ${id}`,
  publication: null,
  executive_summary: "",
  insights: [],
  questions: answers.map((answer, i) => ({
    id: id * 10 + i, theme: null, name: "Name", answer, answer_theme: null,
  })),
})
const data: ThemeQuestions = {
  articles: [article(1, null), article(2, "yes"), article(3, "yes", null)],
  total: 4,
  answered: 2,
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
})
