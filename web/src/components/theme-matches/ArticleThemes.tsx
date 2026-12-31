import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { ThemeEditor } from "@/components/theme-matches/ThemeEditor"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { THEME_MATCHES_KEY, useThemeDecisions } from "@/hooks/use-theme-decisions"
import { themeListApi } from "@/lib/api/theme-list"
import { themeMatchesApi, type ArticleThemes as Themes } from "@/lib/api/theme-matches"
import { themeOptions } from "@/lib/theme-list"
import { fittingThemes, unsureThemes } from "@/lib/theme-matches"

/** The themes of one article, for its page. Empty for articles that get none, such as roundups. */
export function ArticleThemes({ id, title }: { id: number; title: string }) {
  const [open, setOpen] = useState(false)
  const key = [...THEME_MATCHES_KEY, "article", id]
  const { data, error, isLoading } = useQuery({
    queryKey: key,
    queryFn: () => themeMatchesApi.readArticle(id),
  })
  const { data: list } = useQuery({
    queryKey: ["theme-list"],
    queryFn: themeListApi.read,
    enabled: open,
  })
  const decide = useThemeDecisions<Themes>(key, (data, _id, change) => change(data))

  if (isLoading) return <Skeleton className="h-8 w-64" />
  if (error) return <p className="text-sm">The themes could not be loaded: {error.message}</p>
  if (!data) return null
  if (data.state === "open") {
    return <p className="text-sm">This article is not matched to your themes yet.</p>
  }
  if (data.state === "hidden") {
    return (
      <p className="text-sm">
        The themes are hidden until you have answered this article's{" "}
        <Link to="/theme-questions" className="underline">theme questions</Link>.
      </p>
    )
  }

  const fitting = fittingThemes(data)
  const unsure = unsureThemes(data).length
  const edit = unsure > 0 ? `Check themes (${unsure})` : "Change themes"
  return (
    <section aria-label="Themes" className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted-foreground">Themes:</span>
        {fitting.map((theme) => (
          <Badge key={theme.slug} variant="secondary">{theme.name}</Badge>
        ))}
        {fitting.length === 0 && <span>{unsure > 0 ? "none yet" : "none"}</span>}
        <Button variant="outline" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Done" : edit}
        </Button>
      </div>
      {open && (
        <ThemeEditor
          id={id}
          title={title}
          article={data}
          options={list ? themeOptions(list) : []}
          onDecide={(themes, decision) => decide({ article: id, themes, decision })}
        />
      )}
    </section>
  )
}
