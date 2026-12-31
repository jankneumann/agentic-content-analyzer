/** Questions about themes, answered to compare the models that match them. */

import type { SummaryPoint, SummaryStructure } from "@/types"

import { apiClient } from "./client"

const BASE = "/kb/theme-questions"

export type ThemeAnswer = "yes" | "no" | "theme" | "none" | "unsure"

/** About a theme (does it fit the article?) or a name (which theme does it mean?). */
export interface ThemeQuestion {
  id: number
  theme: { slug: string; name: string; definition: string | null } | null
  name: string | null
  /** The comparison needs an answer. The others are up to the reader. */
  drawn: boolean
  answer: ThemeAnswer | null
  /** Address of the chosen theme */
  answer_theme: string | null
}

export interface QuestionArticle {
  content_id: number
  title: string
  publication: string | null
  executive_summary: string
  /** Empty for summaries from before points existed */
  structure: SummaryStructure | null
  points: SummaryPoint[]
  insights: string[]
  questions: ThemeQuestion[]
  /** Questions answered with yes, the most important theme first */
  fitting: number[]
}

export interface ThemeQuestions {
  articles: QuestionArticle[]
  /** Drawn questions only, like `answered` */
  total: number
  answered: number
  /** Whether the suggested themes that weren't drawn are included */
  all_suggested: boolean
}

export const themeQuestionsApi = {
  read: () => apiClient.get<ThemeQuestions>(BASE),
  /** Draws questions from the articles of the last days. */
  prepare: (days: number) => apiClient.post<{ questions: number }>(`${BASE}/prepare`, { days }),
  answer: (id: number, answer: ThemeAnswer, theme?: string) =>
    apiClient.put(`${BASE}/${id}`, { answer, theme }),
  /** Adds the suggested themes to questions drawn without them. Keeps all answers. */
  suggestAll: () => apiClient.post(`${BASE}/suggest-all`),
  /** Says that a theme fits an article, whether it was suggested or not. */
  addTheme: (article: number, theme: string) =>
    apiClient.post(`${BASE}/articles/${article}/themes`, { theme }),
  /** Answers no to all themes of an article that are still open. */
  rejectRemaining: (article: number) =>
    apiClient.post(`${BASE}/articles/${article}/reject-remaining`),
  /** Stores the order of the fitting themes, the most important first. */
  order: (article: number, questions: number[]) =>
    apiClient.put(`${BASE}/articles/${article}/order`, { questions }),
}
