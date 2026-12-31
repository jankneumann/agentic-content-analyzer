import type { QuestionArticle, ThemeAnswer, ThemeQuestions } from "@/lib/api/theme-questions"

// The changes below show an answer before the server has replied.

export function withAnswer(
  data: ThemeQuestions,
  id: number,
  answer: ThemeAnswer,
  theme?: string
): ThemeQuestions {
  return changed(data, (article) => {
    if (!article.questions.some((question) => question.id === id)) return article
    let fitting = article.fitting
    if (answer !== "yes") fitting = fitting.filter((other) => other !== id)
    else if (!fitting.includes(id)) fitting = [...fitting, id]
    return {
      ...article,
      questions: article.questions.map((question) =>
        question.id === id ? { ...question, answer, answer_theme: theme ?? null } : question
      ),
      fitting,
    }
  })
}

export function withOrder(data: ThemeQuestions, article: number, fitting: number[]): ThemeQuestions {
  return changed(data, (a) => (a.content_id === article ? { ...a, fitting } : a))
}

export function withRemainingRejected(data: ThemeQuestions, article: number): ThemeQuestions {
  return changed(data, (a) =>
    a.content_id === article
      ? {
          ...a,
          questions: a.questions.map((question) =>
            question.theme && question.answer === null ? { ...question, answer: "no" } : question
          ),
        }
      : a
  )
}

function changed(
  data: ThemeQuestions,
  change: (article: QuestionArticle) => QuestionArticle
): ThemeQuestions {
  const articles = data.articles.map(change)
  const answered = articles
    .flatMap((article) => article.questions)
    .filter((question) => question.drawn && question.answer !== null).length
  return { ...data, articles, answered }
}

/** The list with one entry moved up (-1) or down (1). */
export function moved(ids: number[], index: number, by: -1 | 1): number[] {
  const result = [...ids]
  result.splice(index + by, 0, ...result.splice(index, 1))
  return result
}

/** Position of the next article with an open question after this one, from the start if needed. */
export function nextOpenArticle(data: ThemeQuestions, after = -1): number | undefined {
  const open = data.articles.flatMap((article, i) =>
    article.questions.some((question) => question.drawn && question.answer === null) ? [i] : []
  )
  return open.find((i) => i > after) ?? open[0]
}
