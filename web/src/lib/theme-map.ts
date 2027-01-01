import type { MapArticle, MapTheme, ThemeMapData } from "@/lib/api/theme-map"

export const NOT_GROUPED = "Not grouped yet"
/** Lines of a theme that are always drawn. With all of them, nothing can be seen. */
const STRONGEST = 3
const MOST_PUBLICATIONS = 15
const DAY = 86_400_000

export interface ThemeRow extends MapTheme {
  total: number
  /** Articles in each week */
  weekly: number[]
}

export interface Connection {
  /** Keys of the two ends, see `themeKey` and `publicationKey` */
  ends: [string, string]
  articles: number
  /** From 0 to 1: how many of their articles the two ends share */
  strength: number
}

export interface ThemeMap {
  /** Themes with articles, the most frequent first */
  themes: ThemeRow[]
  publications: { name: string; total: number }[]
  connections: Connection[]
  articles: MapArticle[]
}

export const themeKey = (slug: string) => `theme:${slug}`
export const publicationKey = (name: string) => `publication:${name}`

export interface MapChoice {
  suggested: boolean
  publications: boolean
  /** All areas if empty */
  area: string
}

/** Each article gets the themes to show in `themes`; those without any are left out. */
export function buildThemeMap(data: ThemeMapData, choice: MapChoice): ThemeMap {
  const shown = new Map(
    data.themes
      .filter((theme) => !choice.area || (theme.area ?? NOT_GROUPED) === choice.area)
      .map((theme) => [theme.slug, theme])
  )
  const articles = data.articles
    .map((article) => ({
      ...article,
      themes: [...article.themes, ...(choice.suggested ? article.suggested : [])].filter((slug) =>
        shown.has(slug)
      ),
    }))
    .filter((article) => article.themes.length > 0)

  const weekly = new Map<string, number[]>()
  const publications = new Map<string, number>()
  for (const article of articles) {
    const week = weekOf(data.start, article.published_on)
    for (const slug of article.themes) {
      const counts = weekly.get(slug) ?? Array<number>(data.weeks).fill(0)
      counts[week] += 1
      weekly.set(slug, counts)
    }
    if (article.publication) {
      publications.set(article.publication, (publications.get(article.publication) ?? 0) + 1)
    }
  }
  const themes = [...weekly]
    .map(([slug, counts]) => ({ ...shown.get(slug)!, weekly: counts, total: sum(counts) }))
    .sort((a, b) => b.total - a.total || a.name.localeCompare(b.name))
  const frequent = [...publications]
    .map(([name, total]) => ({ name, total }))
    .sort((a, b) => b.total - a.total || a.name.localeCompare(b.name))
    .slice(0, MOST_PUBLICATIONS)

  return {
    themes,
    publications: choice.publications ? frequent : [],
    connections: connect(articles, choice.publications ? frequent.map((each) => each.name) : []),
    articles: articles.sort((a, b) => b.published_on.localeCompare(a.published_on)),
  }
}

function connect(articles: MapArticle[], publications: string[]): Connection[] {
  const totals = new Map<string, number>()
  const shared = new Map<string, Connection>()
  for (const article of articles) {
    const themes = article.themes.map(themeKey).sort()
    const publication =
      article.publication && publications.includes(article.publication)
        ? [publicationKey(article.publication)]
        : []
    const keys = [...publication, ...themes]
    keys.forEach((key, index) => {
      totals.set(key, (totals.get(key) ?? 0) + 1)
      for (const other of keys.slice(index + 1)) {
        const pair = JSON.stringify([key, other])
        const connection = shared.get(pair) ?? { ends: [key, other], articles: 0, strength: 0 }
        connection.articles += 1
        shared.set(pair, connection)
      }
    })
  }
  const all = [...shared.values()].map((connection) => ({
    ...connection,
    // Plus one, so that two rare themes with one shared article aren't the strongest
    strength:
      connection.articles /
      (1 + Math.sqrt(totals.get(connection.ends[0])! * totals.get(connection.ends[1])!)),
  }))
  all.sort((a, b) => b.strength - a.strength || b.articles - a.articles)
  const drawn = new Map<string, number>()
  return all.filter(({ ends }) => {
    const keep = ends.some((end) => (drawn.get(end) ?? 0) < STRONGEST)
    if (keep) for (const end of ends) drawn.set(end, (drawn.get(end) ?? 0) + 1)
    return keep
  })
}

/** What the page tells about one theme or publication. */
export function describeEnd(map: ThemeMap, key: string) {
  const articles = map.articles.filter((article) => keysOf(article).includes(key))
  const themes = new Map<string, number>()
  const publications = new Map<string, number>()
  for (const article of articles) {
    for (const slug of article.themes) {
      if (themeKey(slug) !== key) themes.set(slug, (themes.get(slug) ?? 0) + 1)
    }
    if (article.publication && publicationKey(article.publication) !== key) {
      publications.set(article.publication, (publications.get(article.publication) ?? 0) + 1)
    }
  }
  const byCount = (counts: Map<string, number>) => [...counts].sort((a, b) => b[1] - a[1])
  return {
    articles,
    themes: byCount(themes).map(([slug, count]) => ({
      name: map.themes.find((theme) => theme.slug === slug)?.name ?? slug,
      key: themeKey(slug),
      count,
    })),
    publications: byCount(publications).map(([name, count]) => ({
      name,
      key: publicationKey(name),
      count,
    })),
  }
}

const keysOf = (article: MapArticle) => [
  ...article.themes.map(themeKey),
  ...(article.publication ? [publicationKey(article.publication)] : []),
]

/** The Mondays of the period, as the API writes days. */
export function weekStarts(start: string, weeks: number): string[] {
  return Array.from({ length: weeks }, (_, week) =>
    new Date(Date.parse(start) + week * 7 * DAY).toISOString().slice(0, 10)
  )
}

const weekOf = (start: string, day: string) =>
  Math.floor((Date.parse(day) - Date.parse(start)) / (7 * DAY))

const sum = (counts: number[]) => counts.reduce((total, count) => total + count, 0)

/** The areas in the order of the list. Each keeps its color whatever is shown. */
export function mapAreas(themes: MapTheme[]): { name: string; color: string }[] {
  const names = [...new Set(themes.map((theme) => theme.area ?? NOT_GROUPED))]
  return names.map((name, index) => ({
    name,
    color:
      name === NOT_GROUPED || index >= 8 ? "var(--muted-foreground)" : `var(--series-${index + 1})`,
  }))
}
