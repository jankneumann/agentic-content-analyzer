import { useState } from "react"
import { Link } from "@tanstack/react-router"

import { ThemeEditor } from "@/components/theme-matches/ThemeEditor"
import { Button } from "@/components/ui/button"
import { useNewTabProps } from "@/hooks/use-pointer-hover"
import type { MatchedArticle, ThemeDecision } from "@/lib/api/theme-matches"
import type { ThemeOptions } from "@/lib/theme-list"
import { fittingThemes, unsureThemes, type ChosenTheme } from "@/lib/theme-matches"

interface ArticleCardProps {
  article: MatchedArticle
  options: ThemeOptions
  onDecide: (themes: ChosenTheme[], decision: ThemeDecision) => void
}

/** An article with its themes. Summary and buttons are open if something is to decide. */
export function ArticleCard({ article, options, onDecide }: ArticleCardProps) {
  const unsure = unsureThemes(article)
  const fitting = fittingThemes(article)
  const [toCheck] = useState(unsure.length > 0)
  const [open, setOpen] = useState(toCheck)
  const newTabProps = useNewTabProps()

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
        <ThemeEditor
          id={article.content_id}
          title={article.title}
          article={article}
          options={options}
          onDecide={onDecide}
        />
      )}
    </li>
  )
}
