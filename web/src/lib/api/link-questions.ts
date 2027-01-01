/** Pairs of articles, judged to compare the models that could find links between articles. */

import type { SummaryPoint, SummaryStructure } from "@/types"

import { apiClient } from "./client"

const BASE = "/kb/link-questions"

export type LinkKind = "same_news" | "builds_on" | "contradicts"

export interface LinkedArticle {
  content_id: number
  title: string
  publication: string | null
  published_on: string
  executive_summary: string
  structure: SummaryStructure | null
  points: SummaryPoint[]
}

export interface LinkPair {
  id: number
  older: LinkedArticle
  newer: LinkedArticle
  /** Empty for no link, null if the reader isn't sure */
  links: LinkKind[] | null
  answered: boolean
}

export interface LinkPairs {
  pairs: LinkPair[]
  total: number
  answered: number
}

export const linkQuestionsApi = {
  read: () => apiClient.get<LinkPairs>(BASE),
  /** Draws pairs from the articles of the last days. */
  prepare: (days: number) => apiClient.post<{ pairs: number }>(`${BASE}/prepare`, { days }),
  answer: (id: number, links: LinkKind[] | null) => apiClient.put(`${BASE}/${id}`, { links }),
}
