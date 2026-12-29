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
  /** Gmail labels its articles came with */
  labels: string[]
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

/** What a Gmail label says about its emails. */
export interface MailLabel {
  label: string
  name: string
  /** Whether its emails are imported */
  enabled: boolean
  /** Areas of the theme list that are always considered */
  areas: string[]
  only_fitting: boolean
  article_type: "single" | "aggregator" | "mixed" | null
}

export const publicationsApi = {
  read: (days: number) => apiClient.get<Publications>(BASE, { params: { days } }),
  /** Judges the next articles only; repeat while some are open. */
  check: (days: number, again: boolean) =>
    apiClient.post<RecognizeResult>(`${BASE}/check`, { days, again }, { timeout: 180_000 }),
  setRule: (publication: string, rule: PublicationRule | null, reason: RejectReason | null = null) =>
    apiClient.put(`${BASE}/rule`, { publication, rule, reason }),
  readLabels: () => apiClient.get<MailLabel[]>(`${BASE}/mail-labels`),
  setLabel: ({ label, enabled, areas, only_fitting }: MailLabel) =>
    apiClient.put(`${BASE}/mail-labels/${encodeURIComponent(label)}`, {
      enabled, areas, only_fitting,
    }),
}
