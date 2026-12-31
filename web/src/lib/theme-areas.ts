import type { ThemeCategory, ThemeData } from "@/types/theme"

/** Analyses without a theme list sort their themes by these. */
const CATEGORY_LABELS: Record<ThemeCategory, string> = {
  ml_ai: "ML / AI",
  devops_infra: "DevOps / Infra",
  data_engineering: "Data Engineering",
  business_strategy: "Business Strategy",
  tools_products: "Tools / Products",
  research_academia: "Research / Academia",
  security: "Security",
  other: "Other",
}

const NOT_GROUPED = "Not grouped yet"
const NOT_LISTED = "Not on your list"
/** Shown last and in grey. */
const REST = [NOT_GROUPED, NOT_LISTED, CATEGORY_LABELS.other]
const GREY = "#6b7280"
const COLORS = ["#3b82f6", "#22c55e", "#f97316", "#a855f7", "#14b8a6", "#ef4444", "#eab308"]

export interface ThemeAreas {
  /** All that occur, in alphabetical order */
  names: string[]
  of: (theme: ThemeData) => string
  color: (area: string) => string
}

/** The areas of an analysis: those of the reader's list, or the categories if it used no list. */
export function themeAreas(themes: ThemeData[]): ThemeAreas {
  const usesList = themes.some((theme) => theme.slug)
  const of = (theme: ThemeData) => {
    if (theme.slug) return theme.area ?? NOT_GROUPED
    return usesList ? NOT_LISTED : (CATEGORY_LABELS[theme.category] ?? CATEGORY_LABELS.other)
  }
  const found = new Set(themes.map(of))
  const named = [...found].filter((name) => !REST.includes(name)).sort()
  return {
    names: [...named, ...REST.filter((name) => found.has(name))],
    of,
    color: (area) => (named.includes(area) ? COLORS[named.indexOf(area) % COLORS.length] : GREY),
  }
}
