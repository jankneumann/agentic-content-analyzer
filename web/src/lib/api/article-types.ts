/** Whether an article has one subject or collects separate items. */

import { apiClient } from "./client"

const BASE = "/kb/article-types"

export type ArticleType = "single" | "aggregator" | "mixed"

export type TypeCounts = Partial<Record<ArticleType, number>>

export interface Errors {
  checked: number
  wrong: number
}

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
  types: TypeCounts
  checked: number
  /** Of the checked ones, where the model was wrong */
  wrong: number
}

export interface ArticleTypes {
  articles: number
  /** Articles the model hasn't answered yet */
  open: number
  model_types: TypeCounts
  /** Checked articles, by whether the model was sure */
  sure: Errors
  unsure: Errors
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
  recognize: (days: number, again: boolean) =>
    apiClient.post<RecognizeResult>(`${BASE}/recognize`, { days, again }, { timeout: 180_000 }),
  setType: (contentId: number, type: ArticleType | null) =>
    apiClient.put(`${BASE}/${contentId}`, { type }),
  setPublication: (publication: string, type: ArticleType | null) =>
    apiClient.put(`${BASE}/publication`, { publication, type }),
}
