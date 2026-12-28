import type {
  ArticleType,
  ArticleTypes,
  PublicationTypes,
  RecognizeResult,
  TypeCounts,
} from "@/lib/api/article-types"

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

/** For example "3 collections, 1 with both" */
export function describeTypes(types: TypeCounts): string {
  return COUNTED.flatMap(([type, one, many]) => {
    const count = types[type] ?? 0
    return count ? [`${count} ${count === 1 ? one : many}`] : []
  }).join(", ")
}

/** For example "The model was wrong on 3 of 9 it was unsure about, and on 0 of 4 it was sure about." */
export function describeErrors({ sure, unsure }: Pick<ArticleTypes, "sure" | "unsure">): string {
  const parts = [
    unsure.checked ? `on ${unsure.wrong} of ${unsure.checked} it was unsure about` : "",
    sure.checked ? `on ${sure.wrong} of ${sure.checked} it was sure about` : "",
  ].filter(Boolean)
  return parts.length ? `The model was wrong ${parts.join(", and ")}.` : ""
}

/** For example "3 collections, 1 with both; 2 checked, 1 wrong" */
export function describePublication(row: PublicationTypes): string {
  const kinds = [describeTypes(row.types)].filter(Boolean)
  const open = row.articles - Object.values(row.types).reduce((sum, count) => sum + count, 0)
  if (open) kinds.push(`${open} open`)
  const checked = row.checked ? `; ${row.checked} checked, ${row.wrong} wrong` : ""
  return kinds.join(", ") + checked
}

/** Ask for the next articles until none is open, or a round brings nothing new. */
export async function recognizeAll(
  next: (again: boolean) => Promise<RecognizeResult>,
  onProgress: (open: number) => void,
  again = false
): Promise<RecognizeResult> {
  for (let first = true; ; first = false) {
    const result = await next(again && first) // Later rounds would drop the first one's answers
    onProgress(result.open)
    if (result.open === 0 || result.recognized === 0) return result
  }
}
