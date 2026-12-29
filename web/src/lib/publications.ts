import type {
  ExampleArticle,
  Publication,
  PublicationRule,
  RejectReason,
} from "@/lib/api/publications"

export const RULE_LABELS: Record<PublicationRule, string> = {
  keep: "Keep",
  check: "Check each article",
  reject: "Reject",
}

export const REASON_LABELS: Record<RejectReason, string> = {
  unrelated: "Unrelated subject",
  marketing: "Mostly advertising",
  language: "Not in English",
  quality: "Low quality",
}

export interface PublicationSections {
  toDecide: Publication[]
  fitting: Publication[]
  notEnglish: Publication[]
  decided: Publication[]
}

/** Sort publications by what the reader has to do with them. */
export function groupPublications(publications: Publication[]): PublicationSections {
  const sections: PublicationSections = { toDecide: [], fitting: [], notEnglish: [], decided: [] }
  for (const row of publications) {
    if (row.rule) sections.decided.push(row)
    else if (row.not_english * 2 > row.articles) sections.notEnglish.push(row)
    else if (row.suggestion === "reject" || row.suggestion === "check") sections.toDecide.push(row)
    else sections.fitting.push(row)
  }
  // The clearest cases first
  sections.toDecide.sort((a, b) => a.relevant / a.judged - b.relevant / b.judged)
  return sections
}

/** For example "2 of 8 articles fit your themes, 1 not in English" */
export function describeFit(row: Publication): string {
  if (!row.articles) return "No articles in this period"
  const parts = []
  if (row.judged) {
    parts.push(`${row.relevant} of ${row.judged} ${row.judged === 1 ? "article fits" : "articles fit"} your themes`)
  }
  if (row.not_english) parts.push(`${row.not_english} not in English`)
  const open = row.articles - row.judged - row.not_english
  if (open > 0) parts.push(`${open} not checked`)
  return parts.join(", ")
}

export function describeExample(article: ExampleArticle): string {
  if (article.english === false) return "Not in English"
  if (article.relevance === null) return "Not checked"
  const percent = Math.round(article.relevance * 100)
  return article.area ? `${article.area}, ${percent}%` : `None of your themes, ${percent}% at most`
}
