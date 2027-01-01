/** When and where the themes on the reader's list are written about. */

import { apiClient } from "./client"

export interface MapTheme {
  slug: string
  name: string
  area: string | null
}

export interface MapArticle {
  content_id: number
  title: string
  publication: string | null
  published_on: string
  /** Publications whose roundups mention it */
  mentioned_by: string[]
  /** Slugs of the themes the reader accepted or the model attached */
  themes: string[]
  /** Slugs of likely themes the reader hasn't decided on */
  suggested: string[]
}

export interface ThemeMapData {
  /** A Monday */
  start: string
  weeks: number
  /** The approved list, in its order */
  themes: MapTheme[]
  /** Only those with a theme */
  articles: MapArticle[]
  /** All single articles of the period, with or without a theme */
  single_articles: number
  not_matched: number
  /** They have open theme questions */
  hidden: number
  /** Before the model comparison, the model only suggests themes */
  compared: boolean
}

export const themeMapApi = {
  read: (weeks: number) => apiClient.get<ThemeMapData>("/kb/theme-map", { params: { weeks } }),
}
