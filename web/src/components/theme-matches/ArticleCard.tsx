import { useState } from "react"
import { Link } from "@tanstack/react-router"

import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { Button } from "@/components/ui/button"
import { useNewTabProps } from "@/hooks/use-pointer-hover"
import type { MatchedArticle, MatchedTheme, ThemeDecision } from "@/lib/api/theme-matches"
import type { ThemeOptions } from "@/lib/theme-list"
import { describeTheme, fittingThemes, unsureThemes } from "@/lib/theme-matches"

const DECISIONS: [ThemeDecision, string][] = [["accepted", "Fits"], ["rejected", "Doesn't fit"]]

interface ArticleCardProps {
  article: MatchedArticle
  /** All themes on the list, to add one that is missing */
  options: ThemeOptions
  onDecide: (themes: Pick<MatchedTheme, "slug" | "name">[], decision: ThemeDecision) => void
}

/** An article with its themes. Summary and buttons are open if something is to decide. */
export function ArticleCard({ article, options, onDecide }: ArticleCardProps) {
  const unsure = unsureThemes(article)
  const fitting = fittingThemes(article)
  const [toCheck] = useState(unsure.length > 0)
  const [open, setOpen] = useState(toCheck)
  const newTabProps = useNewTabProps()
  const known = new Set(article.themes.map((theme) => theme.slug))
  const missing = options.map((group) => ({
    ...group,
    options: group.options.filter((option) => !known.has(option.value)),
  }))
  const add = (slug: string) => {
    const option = missing.flatMap((group) => group.options).find((o) => o.value === slug)
    if (option) onDecide([{ slug, name: option.label }], "accepted")
  }

  return (
    <li className="space-y-3 py-5">
      <div className="space-y-1">
        <h3 className="font-medium break-words">
          <Link
            to="/contents/$id"
            params={{ id: String(article.content_id) }}
            className="underline"
            {...newTabProps}
          >
            {article.title}
          </Link>
        </h3>
        <p className="text-muted-foreground text-sm break-words">
          {article.publication}
          {article.mentioned_by.length > 0 &&
            `${article.publication ? " · " : ""}Mentioned by ${article.mentioned_by.join(", ")}`}
        </p>
      </div>
      <p className="text-sm">
        <span className="font-medium">Themes: </span>
        {fitting.map((theme) => theme.name).join(", ") || (unsure.length > 0 ? "none yet" : "none")}
      </p>
      <details open={toCheck} className="text-sm">
        <summary className="cursor-pointer">Summary</summary>
        <p className="mt-2 break-words">{article.summary}</p>
      </details>

      {!open ? (
        <Button variant="outline" size="sm" onClick={() => setOpen(true)}>Change themes</Button>
      ) : (
        <>
          {article.themes.length > 0 && (
            <ul className="divide-y border-y">
              {article.themes.map((theme) => (
                <li
                  key={theme.slug}
                  role="group"
                  aria-label={theme.name}
                  className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-2"
                >
                  <div className="min-w-0">
                    <p className="font-medium break-words">{theme.name}</p>
                    <p className="text-muted-foreground text-sm">{describeTheme(theme)}</p>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    {DECISIONS.map(([decision, label]) => (
                      <Button
                        key={decision}
                        size="sm"
                        variant={theme.state === decision ? "default" : "outline"}
                        aria-pressed={theme.state === decision}
                        onClick={() => onDecide([theme], decision)}
                      >
                        {label}
                      </Button>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-col gap-2 sm:flex-row">
            {unsure.length > 1 && (
              <Button variant="outline" onClick={() => onDecide(unsure, "rejected")}>
                The remaining {unsure.length} don't fit
              </Button>
            )}
            <div className="min-w-0 sm:w-72">
              <NativeSelect
                id={`add-theme-${article.content_id}`}
                label={`Add a missing theme to ${article.title}`}
                value=""
                onChange={add}
                empty="Add a missing theme"
                groups={missing}
              />
            </div>
          </div>
        </>
      )}
    </li>
  )
}
