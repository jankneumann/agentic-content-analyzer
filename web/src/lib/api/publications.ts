/** Which newsletters and feeds belong to the reader's themes. */

import type { RecognizeResult } from "./article-types"
import { apiClient } from "./client"

const BASE = "/kb/publications"

export type PublicationRule = "keep" | "check" | "reject"
export type RejectReason = "unrelated" | "marketing" | "language" | "quality"

export interface ExampleArticle {
  content_id: number
  title: string
  /** Null: not checked yet */
  english: boolean | null
  relevance: number | null
  /** The area of the theme list it belongs to, if any */
  area: string | null
}

export interface Publication {
  publication: string
  /** The reader's decision */
  rule: PublicationRule | null
  reason: RejectReason | null
  /** The model's */
  suggestion: PublicationRule | null
  articles: number
  judged: number
  /** Of the judged ones */
  relevant: number
  not_english: number
  examples: ExampleArticle[]
}

export interface Publications {
  /** Articles the model hasn't judged yet */
  open: number
  has_themes: boolean
  publications: Publication[]
}

export const publicationsApi = {
  read: (days: number) => apiClient.get<Publications>(BASE, { params: { days } }),
  /** Judges the next articles only; repeat while some are open. */
  check: (days: number, again: boolean) =>
    apiClient.post<RecognizeResult>(`${BASE}/check`, { days, again }, { timeout: 180_000 }),
  setRule: (publication: string, rule: PublicationRule | null, reason: RejectReason | null = null) =>
    apiClient.put(`${BASE}/rule`, { publication, rule, reason }),
}
