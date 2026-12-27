import type { ReactNode } from "react"
import { AlertCircle, CheckCircle, Clock, Filter, Loader2 } from "lucide-react"

import type { ContentStatus } from "@/types"

interface StatusDisplay {
  label: string
  variant: "default" | "secondary" | "destructive" | "outline"
  icon: ReactNode
}

const spinner = <Loader2 className="h-3 w-3 animate-spin" />
const check = <CheckCircle className="h-3 w-3" />

export const CONTENT_STATUS_DISPLAY: Record<ContentStatus, StatusDisplay> = {
  pending: {
    label: "Pending",
    variant: "secondary",
    icon: <Clock className="h-3 w-3" />,
  },
  parsing: { label: "Parsing", variant: "outline", icon: spinner },
  parsed: { label: "Parsed", variant: "outline", icon: check },
  processing: { label: "Processing", variant: "outline", icon: spinner },
  completed: { label: "Completed", variant: "default", icon: check },
  failed: {
    label: "Failed",
    variant: "destructive",
    icon: <AlertCircle className="h-3 w-3" />,
  },
  filtered_out: {
    label: "Filtered out",
    variant: "outline",
    icon: <Filter className="h-3 w-3" />,
  },
}
