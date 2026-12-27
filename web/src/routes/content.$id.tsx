/**
 * Article Page
 *
 * One article at its own address.
 *
 * Route: /contents/:id
 */

import { createRoute } from "@tanstack/react-router"

import { Route as rootRoute } from "./__root"
import { ContentReader, ReadingPage } from "@/components/reading"
import { useContent } from "@/hooks/use-contents"

export const ContentRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "contents/$id",
  component: ContentPage,
})

function ContentPage() {
  const { id } = ContentRoute.useParams()
  const { data: content, isLoading, error } = useContent(Number(id))

  return (
    <ReadingPage
      title={content?.title}
      isLoading={isLoading}
      problem={
        content
          ? null
          : `The article could not be loaded: ${error?.message ?? "not found"}`
      }
    >
      {content && <ContentReader key={content.id} content={content} />}
    </ReadingPage>
  )
}
