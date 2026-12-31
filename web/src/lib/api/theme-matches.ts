/** Which themes articles have, and the reader's decisions about them. */

import { apiClient } from "./client"

const BASE = "/kb/theme-matches"

export type ThemeDecision = "accepted" | "rejected"

export interface MatchedTheme {
  slug: string
  name: string
  /** Null: no model judged it */
  probability: number | null
  /** Accepted and rejected by the reader, attached by the model; unsure is still to decide */
  state: ThemeDecision | "attached" | "unsure"
}

export interface MatchedArticle {
  content_id: number
  title: string
  publication: string | null
  summary: string
  /** Publications whose roundups mention it */
  mentioned_by: string[]
  /** Hidden: it still has open theme questions */
  state: "matched" | "open" | "hidden"
  /** The most probable first */
  themes: MatchedTheme[]
}

export interface Website {
  website: string
  read: number
  not_read: number
  left_out: number
}

export interface ThemeMatches {
  articles: MatchedArticle[]
  /** What became of the originals behind the news of roundups */
  websites: Website[]
  /** Before the model comparison, the reader decides on every theme */
  compared: boolean
}

export const themeMatchesApi = {
  read: (days: number) => apiClient.get<ThemeMatches>(BASE, { params: { days } }),
  decide: (article: number, themes: string[], decision: ThemeDecision) =>
    apiClient.put(`${BASE}/${article}`, { themes, decision }),
}
