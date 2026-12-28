/** Questions about themes, answered to compare the models that match them. */

import { apiClient } from "./client"

const BASE = "/kb/theme-questions"

export type ThemeAnswer = "yes" | "no" | "theme" | "none" | "unsure"

/** About a theme (does it fit the article?) or a name (which theme does it mean?). */
export interface ThemeQuestion {
  id: number
  theme: { name: string; definition: string | null } | null
  name: string | null
  answer: ThemeAnswer | null
  /** Address of the chosen theme */
  answer_theme: string | null
}

export interface QuestionArticle {
  content_id: number
  title: string
  publication: string | null
  executive_summary: string
  insights: string[]
  questions: ThemeQuestion[]
}

export interface ThemeQuestions {
  articles: QuestionArticle[]
  total: number
  answered: number
}

export const themeQuestionsApi = {
  read: () => apiClient.get<ThemeQuestions>(BASE),
  /** Draws questions from the articles of the last days. */
  prepare: (days: number) => apiClient.post<{ questions: number }>(`${BASE}/prepare`, { days }),
  answer: (id: number, answer: ThemeAnswer, theme?: string) =>
    apiClient.put(`${BASE}/${id}`, { answer, theme }),
}
