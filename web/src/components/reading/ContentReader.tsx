/**
 * An article, for reading
 *
 * Used both in the dialog on the Contents page and on an article's own page.
 */

import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { BookOpen, Code, ExternalLink, Sparkles } from "lucide-react"
import { formatDistanceToNow } from "date-fns"
import ReactMarkdown from "react-markdown"

import { ArticleThemes } from "@/components/theme-matches/ArticleThemes"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Toggle } from "@/components/ui/toggle"
import { useNewTabProps } from "@/hooks/use-pointer-hover"
import { getContentSourceDisplay } from "@/lib/content-source-display"
import { CONTENT_STATUS_DISPLAY } from "@/lib/content-status-display"
import type { Content } from "@/types"
import { parseUtc } from "@/lib/dates"

export function ContentReader({ content }: { content: Content }) {
  const [showRawMarkdown, setShowRawMarkdown] = useState(false)
  const newTabProps = useNewTabProps()
  const source = getContentSourceDisplay(content.source_type)
  const status = CONTENT_STATUS_DISPLAY[content.status]

  return (
    <div className="mx-auto max-w-5xl space-y-4 py-4">
      <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
        {content.author && (
          <div className="flex items-center gap-1.5">
            <span className="text-muted-foreground">Author:</span>
            <span className="font-medium">{content.author}</span>
          </div>
        )}
        {content.publication && (
          <div className="flex items-center gap-1.5">
            <span className="text-muted-foreground">Publication:</span>
            <span className="font-medium">{content.publication}</span>
          </div>
        )}
        <div className="flex items-center gap-1.5">
          <span className="text-muted-foreground">Source:</span>
          <Badge variant="outline" className="gap-1">
            {source.icon}
            {source.label}
          </Badge>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-muted-foreground">Status:</span>
          <Badge variant={status.variant} className="gap-1">
            {status.icon}
            {status.label}
          </Badge>
        </div>
        {content.published_date && (
          <div className="flex items-center gap-1.5">
            <span className="text-muted-foreground">Published:</span>
            <span>
              {formatDistanceToNow(parseUtc(content.published_date), {
                addSuffix: true,
              })}
            </span>
          </div>
        )}
        {content.parser_used && (
          <div className="flex items-center gap-1.5">
            <span className="text-muted-foreground">Parser:</span>
            <span className="font-mono text-xs">{content.parser_used}</span>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {content.status === "completed" && (
          <>
            <Button variant="outline" size="sm" asChild>
              <Link
                to="/summaries/$id"
                params={{ id: String(content.id) }}
                {...newTabProps}
              >
                <Sparkles className="mr-2 h-4 w-4" />
                Read summary
              </Link>
            </Button>
            <Button variant="outline" size="sm" asChild>
              <Link
                to="/review/summary/$id"
                params={{ id: String(content.id) }}
                search={{ source: "content" }}
              >
                Review Summary
              </Link>
            </Button>
          </>
        )}
        {/^https?:\/\//.test(content.source_url ?? "") && (
          <Button variant="outline" size="sm" asChild>
            <a
              href={content.source_url!}
              target="_blank"
              rel="noopener noreferrer"
            >
              <ExternalLink className="mr-2 h-4 w-4" />
              View Original
            </a>
          </Button>
        )}
        <div className="ml-auto flex items-center gap-1">
          <Toggle
            size="sm"
            pressed={!showRawMarkdown}
            onPressedChange={() => setShowRawMarkdown(false)}
            aria-label="Rendered view"
            title="Rendered view"
          >
            <BookOpen className="h-4 w-4" />
          </Toggle>
          <Toggle
            size="sm"
            pressed={showRawMarkdown}
            onPressedChange={() => setShowRawMarkdown(true)}
            aria-label="Raw markdown"
            title="Raw markdown"
          >
            <Code className="h-4 w-4" />
          </Toggle>
        </div>
      </div>

      <ArticleThemes id={content.id} title={content.title} />

      <div className="border-t pt-4">
        {!content.markdown_content ? (
          <p className="text-muted-foreground italic">No content available</p>
        ) : showRawMarkdown ? (
          <pre className="text-muted-foreground bg-muted/50 rounded-md p-4 font-mono text-sm break-words whitespace-pre-wrap">
            {content.markdown_content}
          </pre>
        ) : (
          <div className="prose max-w-none break-words">
            <ReactMarkdown>{content.markdown_content}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  )
}
