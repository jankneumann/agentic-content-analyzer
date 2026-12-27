/**
 * Link to an article's summary, with a preview
 *
 * With a mouse, hovering shows the preview and clicking opens the summary
 * in a new browser tab. On a touch screen there is no hover, so a tap shows
 * the preview, which has its own link to open the summary.
 */

import * as React from "react"
import { Link } from "@tanstack/react-router"

import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import { Skeleton } from "@/components/ui/skeleton"
import { useNewTabProps, usePointerHover } from "@/hooks/use-pointer-hover"
import { useSummaryByContent } from "@/hooks/use-summaries"
import { cn } from "@/lib/utils"

const OPEN_DELAY_MS = 250
const CLOSE_DELAY_MS = 200

interface ArticleLinkProps {
  contentId: number
  /** Accessible name, when the visible text is only a number */
  label?: string
  className?: string
  children: React.ReactNode
}

export function ArticleLink({
  contentId,
  label,
  className,
  children,
}: ArticleLinkProps) {
  const [isOpen, setIsOpen] = React.useState(false)
  const timer = React.useRef<number | undefined>(undefined)
  const canHover = usePointerHover()
  const newTabProps = useNewTabProps()

  React.useEffect(() => () => window.clearTimeout(timer.current), [])

  const setOpenAfter = (open: boolean, delay: number) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setIsOpen(open), delay)
  }
  // Moving the mouse from the link into the preview must not close it
  const hoverProps = canHover
    ? {
        onMouseEnter: () => setOpenAfter(true, OPEN_DELAY_MS),
        onMouseLeave: () => setOpenAfter(false, CLOSE_DELAY_MS),
      }
    : {}

  return (
    <Popover open={isOpen} onOpenChange={setIsOpen}>
      <PopoverAnchor asChild>
        <Link
          to="/summaries/$id"
          params={{ id: String(contentId) }}
          {...newTabProps}
          {...hoverProps}
          aria-label={label}
          className={cn(
            "text-primary underline decoration-dotted underline-offset-2 hover:decoration-solid",
            className
          )}
          onClick={(event) => {
            window.clearTimeout(timer.current)
            if (canHover) {
              setIsOpen(false)
            } else {
              event.preventDefault()
              setIsOpen(true)
            }
          }}
        >
          {children}
        </Link>
      </PopoverAnchor>
      <PopoverContent
        {...hoverProps}
        aria-label="Summary preview"
        // Hovering must not move the keyboard focus out of the text
        onOpenAutoFocus={(event) => event.preventDefault()}
        onCloseAutoFocus={(event) => event.preventDefault()}
      >
        <SummaryPreviewCard contentId={contentId} />
      </PopoverContent>
    </Popover>
  )
}

function SummaryPreviewCard({ contentId }: { contentId: number }) {
  const newTabProps = useNewTabProps()
  const {
    data: summary,
    isLoading,
    isError,
  } = useSummaryByContent(String(contentId))

  if (isLoading) {
    return (
      <div className="space-y-2" aria-label="Loading preview">
        <Skeleton className="h-4 w-3/4" />
        <Skeleton className="h-16 w-full" />
      </div>
    )
  }

  if (!summary) {
    return (
      <div className="space-y-2 text-sm">
        <p className="text-muted-foreground">
          {isError
            ? "The preview could not be loaded."
            : "This article has no summary."}
        </p>
        <Link
          to="/contents/$id"
          params={{ id: String(contentId) }}
          {...newTabProps}
          className="text-primary font-medium underline underline-offset-2"
        >
          Open article
        </Link>
      </div>
    )
  }

  return (
    <div className="space-y-2 text-sm">
      <div>
        <p className="font-medium">
          {summary.title ?? `Article ${contentId}`}
        </p>
        {summary.publication && (
          <p className="text-muted-foreground text-xs">{summary.publication}</p>
        )}
      </div>
      <p className="line-clamp-6 leading-relaxed">
        {summary.executive_summary}
      </p>
      <Link
        to="/summaries/$id"
        params={{ id: String(contentId) }}
        {...newTabProps}
        className="text-primary inline-block font-medium underline underline-offset-2"
      >
        Open summary
      </Link>
    </div>
  )
}
