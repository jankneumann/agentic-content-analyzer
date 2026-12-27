import type { ThemeAnswer, ThemeQuestions } from "@/lib/api/theme-questions"

/** The list with one answer changed, to show it before the server has replied. */
export function withAnswer(
  data: ThemeQuestions,
  id: number,
  answer: ThemeAnswer,
  theme?: string
): ThemeQuestions {
  const articles = data.articles.map((article) => ({
    ...article,
    questions: article.questions.map((question) =>
      question.id === id ? { ...question, answer, answer_theme: theme ?? null } : question
    ),
  }))
  const answered = articles.flatMap((a) => a.questions).filter((q) => q.answer !== null).length
  return { ...data, articles, answered }
}

/** Position of the next article with an open question after this one, from the start if needed. */
export function nextOpenArticle(data: ThemeQuestions, after = -1): number | undefined {
  const open = data.articles.flatMap((article, i) =>
    article.questions.some((question) => question.answer === null) ? [i] : []
  )
  return open.find((i) => i > after) ?? open[0]
}
