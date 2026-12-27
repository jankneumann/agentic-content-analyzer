import { format } from "date-fns"

import type { DigestDetail } from "@/types"

/** For example "Daily digest covering Dec 24 - Dec 25, 2026" */
export function describeDigest(digest: DigestDetail): string {
  const type = digest.digest_type === "daily" ? "Daily" : "Weekly"
  if (!digest.period_start || !digest.period_end) return `${type} digest`
  const start = format(new Date(digest.period_start), "MMM d")
  const end = format(new Date(digest.period_end), "MMM d, yyyy")
  return `${type} digest covering ${start} - ${end}`
}
