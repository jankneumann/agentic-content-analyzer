import type { ArticleType, PublicationTypes, RecognizeResult } from "@/lib/api/article-types"

export const TYPE_LABELS: Record<ArticleType, string> = {
  single: "Single article",
  aggregator: "News collection",
  mixed: "Both",
}

const COUNTED: [ArticleType, string, string][] = [
  ["single", "single article", "single articles"],
  ["aggregator", "collection", "collections"],
  ["mixed", "with both", "with both"],
]

/** For example "3 collections, 1 with both; 2 checked, 1 wrong" */
export function describePublication(row: PublicationTypes): string {
  const kinds = COUNTED.flatMap(([type, one, many]) => {
    const count = row.types[type] ?? 0
    return count ? [`${count} ${count === 1 ? one : many}`] : []
  })
  const open = row.articles - Object.values(row.types).reduce((sum, count) => sum + count, 0)
  if (open) kinds.push(`${open} open`)
  const checked = row.checked ? `; ${row.checked} checked, ${row.wrong} wrong` : ""
  return kinds.join(", ") + checked
}

/** Ask for the next articles until none is open, or a round brings nothing new. */
export async function recognizeAll(
  next: () => Promise<RecognizeResult>,
  onProgress: (open: number) => void
): Promise<RecognizeResult> {
  for (;;) {
    const result = await next()
    onProgress(result.open)
    if (result.open === 0 || result.recognized === 0) return result
  }
}
