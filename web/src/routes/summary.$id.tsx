/**
 * Summary Page
 *
 * One article's summary at its own address. The ID is the article's, the
 * same number digests cite as "[160]".
 *
 * Route: /summaries/:id
 */

import { createRoute } from "@tanstack/react-router"

import { Route as rootRoute } from "./__root"
import { ReadingPage, SummaryReader } from "@/components/reading"
import { useSummaryByContent } from "@/hooks"

export const SummaryRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "summaries/$id",
  component: SummaryPage,
})

function SummaryPage() {
  const { id } = SummaryRoute.useParams()
  const { data: summary, isLoading, error } = useSummaryByContent(id)

  return (
    <ReadingPage
      title={summary && (summary.title ?? `Summary of article ${id}`)}
      description={summary?.publication ?? undefined}
      isLoading={isLoading}
      problem={
        error
          ? `The summary could not be loaded: ${error.message}`
          : summary
            ? null
            : `Article ${id} has no summary.`
      }
    >
      {summary && <SummaryReader summary={summary} />}
    </ReadingPage>
  )
}
