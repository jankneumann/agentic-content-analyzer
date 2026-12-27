import { Link } from "@tanstack/react-router"
import { SquareArrowOutUpRight } from "lucide-react"

import { useNewTabProps } from "@/hooks/use-pointer-hover"

interface OpenAsPageLinkProps {
  to: "/summaries/$id" | "/contents/$id" | "/digests/$id"
  id: number
}

/** Opens what a dialog shows as its own page: a new tab on a computer */
export function OpenAsPageLink({ to, id }: OpenAsPageLinkProps) {
  const newTabProps = useNewTabProps()
  return (
    <Link
      to={to}
      params={{ id: String(id) }}
      {...newTabProps}
      className="text-primary inline-flex w-fit items-center gap-1.5 text-sm underline underline-offset-2"
    >
      <SquareArrowOutUpRight className="h-3.5 w-3.5" />
      {newTabProps.target ? "Open in new tab" : "Open as page"}
    </Link>
  )
}
