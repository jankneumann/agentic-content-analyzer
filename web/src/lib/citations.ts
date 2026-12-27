/**
 * Citations in digest text
 *
 * Digests cite articles by database ID in square brackets: "[160]",
 * "[18][23]" or "[18, 23]". These helpers find the citations and the
 * places in a digest that cite each article.
 */

import type { DigestDetail, DigestSection } from "@/types"

export type TextPart =
  | { kind: "text"; text: string }
  | { kind: "citation"; contentId: number }
  | { kind: "url"; url: string }

const LINKS = /\[(\d+(?:\s*,\s*\d+)*)\]|(https?:\/\/[^\s<>"[\]]+)/g

/** Drop punctuation that ends the sentence, not the address */
function trimUrl(url: string): string {
  let end = url.length
  while (end > 0) {
    const last = url[end - 1]
    const isUnopenedParenthesis =
      last === ")" && !url.slice(0, end).includes("(")
    if (!".,;:!?'*".includes(last) && !isUnopenedParenthesis) break
    end -= 1
  }
  return url.slice(0, end)
}

/**
 * Split text into plain text, citations and web addresses
 *
 * A number in brackets only counts as a citation when it is one of the
 * digest's own articles, so "[2025]" stays plain text.
 */
export function splitCitedText(
  text: string,
  knownIds: ReadonlySet<number>
): TextPart[] {
  const parts: TextPart[] = []
  let position = 0
  const pushText = (end: number) => {
    if (end > position) {
      parts.push({ kind: "text", text: text.slice(position, end) })
    }
  }

  for (const match of text.matchAll(LINKS)) {
    if (match[2]) {
      const url = trimUrl(match[2])
      pushText(match.index)
      parts.push({ kind: "url", url })
      position = match.index + url.length
      continue
    }
    const ids = match[1].split(",").map(Number)
    if (!ids.every((id) => knownIds.has(id))) continue
    pushText(match.index)
    parts.push(
      ...ids.map((contentId) => ({ kind: "citation" as const, contentId }))
    )
    position = match.index + match[0].length
  }
  pushText(text.length)
  return parts
}

/** The digest's three lists of sections, in reading order */
export const DIGEST_GROUPS = [
  { key: "strategic", field: "strategic_insights", label: "Strategic" },
  { key: "technical", field: "technical_developments", label: "Technical" },
  { key: "trends", field: "emerging_trends", label: "Trends" },
] as const

export type DigestGroupKey = (typeof DIGEST_GROUPS)[number]["key"]

/** A section of the digest that cites an article */
export interface CitingSection {
  group: DigestGroupKey
  groupLabel: string
  index: number
  title: string
}

/** IDs of every article the digest was made from */
export function digestArticleIds(digest: DigestDetail): Set<number> {
  const ids = new Set(digest.source_content_ids ?? [])
  for (const source of digest.sources ?? []) {
    if (source.content_id != null) ids.add(source.content_id)
  }
  return ids
}

/** For each cited article, the sections that cite it */
export function findCitingSections(
  digest: DigestDetail,
  knownIds: ReadonlySet<number>
): Map<number, CitingSection[]> {
  const citedBy = new Map<number, CitingSection[]>()
  for (const { key, field, label } of DIGEST_GROUPS) {
    const sections: DigestSection[] = digest[field] ?? []
    sections.forEach((section, index) => {
      const text = [
        section.summary,
        ...(section.details ?? []),
        section.continuity ?? "",
      ].join("\n")
      const ids = new Set(
        splitCitedText(text, knownIds).flatMap((part) =>
          part.kind === "citation" ? [part.contentId] : []
        )
      )
      for (const id of ids) {
        const sectionsForId = citedBy.get(id) ?? []
        sectionsForId.push({
          group: key,
          groupLabel: label,
          index,
          title: section.title,
        })
        citedBy.set(id, sectionsForId)
      }
    })
  }
  return citedBy
}
