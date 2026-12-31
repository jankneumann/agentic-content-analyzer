import type { SummaryStructure } from "@/types"

/** What the points of an article are; the same words as in the exported Markdown. */
export function pointsHeading(structure?: SummaryStructure | null): string {
  if (structure === "ideas") return "Ideas"
  if (structure === "news") return "News Items"
  return "Main Points"
}
