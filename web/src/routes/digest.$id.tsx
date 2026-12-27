/**
 * Digest Page
 *
 * One digest at its own address.
 *
 * Route: /digests/:id
 */

import { createRoute } from "@tanstack/react-router"

import { Route as rootRoute } from "./__root"
import { DigestReader, ReadingPage } from "@/components/reading"
import { useDigest } from "@/hooks"
import { describeDigest } from "@/lib/digest-display"

export const DigestRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "digests/$id",
  component: DigestPage,
})

function DigestPage() {
  const { id } = DigestRoute.useParams()
  const { data: digest, isLoading, error } = useDigest(Number(id))

  return (
    <ReadingPage
      title={digest?.title}
      description={digest && describeDigest(digest)}
      isLoading={isLoading}
      problem={
        digest
          ? null
          : `The digest could not be loaded: ${error?.message ?? "not found"}`
      }
    >
      {digest && <DigestReader key={digest.id} digest={digest} />}
    </ReadingPage>
  )
}
