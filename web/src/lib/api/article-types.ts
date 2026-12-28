/** Whether an article has one subject or collects separate items. */

import { apiClient } from "./client"

const BASE = "/kb/article-types"

export type ArticleType = "single" | "aggregator" | "mixed"

export interface TypedArticle {
  content_id: number
  title: string
  publication: string | null
  executive_summary: string
  model_type: ArticleType
  reader_type: ArticleType | null
}

export interface PublicationTypes {
  publication: string
  /** Set by the reader for all issues */
  always: ArticleType | null
  articles: number
  types: Partial<Record<ArticleType, number>>
  checked: number
  /** Of the checked ones, where the model was wrong */
  wrong: number
}

export interface ArticleTypes {
  articles: number
  /** Articles without a type */
  open: number
  checked: number
  wrong: number
  to_check: TypedArticle[]
  publications: PublicationTypes[]
}

export interface RecognizeResult {
  recognized: number
  failed: number
  open: number
  error: string | null
}

export const articleTypesApi = {
  read: (days: number) => apiClient.get<ArticleTypes>(BASE, { params: { days } }),
  /** Recognizes the next articles only; repeat while some are open. */
  recognize: (days: number) =>
    apiClient.post<RecognizeResult>(`${BASE}/recognize`, { days }, { timeout: 180_000 }),
  setType: (contentId: number, type: ArticleType | null) =>
    apiClient.put(`${BASE}/${contentId}`, { type }),
  setPublication: (publication: string, type: ArticleType | null) =>
    apiClient.put(`${BASE}/publication`, { publication, type }),
}
