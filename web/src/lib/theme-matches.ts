import type {
  MatchedArticle,
  MatchedTheme,
  ThemeDecision,
  ThemeMatches,
} from "@/lib/api/theme-matches"

/** An article gets no more from the model. Then a decision can change its other themes too. */
export const MAX_THEMES = 10

export interface MatchSections {
  toCheck: MatchedArticle[]
  done: MatchedArticle[]
  /** Not matched yet */
  open: number
  hidden: number
}

/** Newest articles first. Those in `stay` are kept under "to check" after the last decision. */
export function groupMatches(articles: MatchedArticle[], stay: Set<number>): MatchSections {
  const sections: MatchSections = { toCheck: [], done: [], open: 0, hidden: 0 }
  for (const article of [...articles].reverse()) {
    if (article.state !== "matched") sections[article.state] += 1
    else if (stay.has(article.content_id) || unsureThemes(article).length > 0) {
      sections.toCheck.push(article)
    } else sections.done.push(article)
  }
  return sections
}

export function unsureThemes(article: MatchedArticle): MatchedTheme[] {
  return article.themes.filter((theme) => theme.state === "unsure")
}

export function fittingThemes(article: MatchedArticle): MatchedTheme[] {
  return article.themes.filter((theme) => theme.state === "accepted" || theme.state === "attached")
}

/** Shows a decision before the server has replied. Themes that weren't suggested are added. */
export function withDecision(
  data: ThemeMatches,
  id: number,
  chosen: Pick<MatchedTheme, "slug" | "name">[],
  state: ThemeDecision
): ThemeMatches {
  const slugs = new Set(chosen.map((theme) => theme.slug))
  return {
    ...data,
    articles: data.articles.map((article) => {
      if (article.content_id !== id) return article
      const known = new Set(article.themes.map((theme) => theme.slug))
      const added = chosen.filter((theme) => !known.has(theme.slug))
      return {
        ...article,
        themes: [
          ...article.themes.map((theme) => (slugs.has(theme.slug) ? { ...theme, state } : theme)),
          ...added.map(({ slug, name }) => ({ slug, name, probability: null, state })),
        ],
      }
    }),
  }
}

/** For example "Model: 72%" */
export function describeTheme(theme: MatchedTheme): string {
  if (theme.probability !== null) return `Model: ${Math.round(theme.probability * 100)}%`
  return theme.state === "unsure" ? "The model gave no answer" : "Not judged by a model"
}
