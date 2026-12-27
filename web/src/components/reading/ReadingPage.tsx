/**
 * Page for reading one item at its own address
 *
 * Shows the item's title in the browser tab, and a message while the item
 * loads or when it can't be shown.
 */

import { useEffect, type ReactNode } from "react"
import { AlertCircle, Loader2 } from "lucide-react"

import { PageContainer } from "@/components/layout"

interface ReadingPageProps {
  title?: string | null
  description?: string
  isLoading: boolean
  /** Why there is nothing to show, once loading has finished */
  problem: string | null
  children: ReactNode
}

export function ReadingPage({
  title,
  description,
  isLoading,
  problem,
  children,
}: ReadingPageProps) {
  useEffect(() => {
    if (!title) return
    const previousTitle = document.title
    document.title = title
    return () => {
      document.title = previousTitle
    }
  }, [title])

  if (isLoading || problem) {
    return (
      <div className="flex h-full items-center justify-center gap-2 p-8">
        {isLoading ? (
          <Loader2
            className="text-muted-foreground h-8 w-8 animate-spin"
            aria-label="Loading"
          />
        ) : (
          <>
            <AlertCircle className="text-destructive h-5 w-5 shrink-0" />
            <p>{problem}</p>
          </>
        )}
      </div>
    )
  }

  return (
    <PageContainer
      title={title ?? undefined}
      description={description}
      // The page itself must scroll for headings to stay visible
      className="overflow-visible"
      contentClassName="bg-background px-4 py-2 sm:px-6"
    >
      {children}
    </PageContainer>
  )
}
