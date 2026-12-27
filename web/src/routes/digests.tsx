/**
 * Digests Page
 *
 * Displays daily and weekly digest documents.
 * Supports review workflow and revision.
 *
 * Route: /digests
 */

import { useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import {
  FileText,
  Plus,
  RefreshCw,
  Clock,
  CheckCircle,
  AlertCircle,
  Loader2,
  Eye,
  ThumbsUp,
  ThumbsDown,
  FileSearch,
} from "lucide-react"
import { formatDistanceToNow } from "date-fns"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { SearchInput } from "@/components/ui/search-input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  SortableTableHead,
} from "@/components/ui/table"
import { Skeleton } from "@/components/ui/skeleton"
import {
  DigestReader,
  OpenAsPageLink,
  ReadingDialog,
} from "@/components/reading"
import {
  useDigests,
  useDigestStats,
  useDigest,
  useGenerateDigest,
  useApproveDigest,
  useRejectDigest,
} from "@/hooks"
import { describeDigest } from "@/lib/digest-display"
import { useBackgroundTasks } from "@/contexts/BackgroundTasksContext"
import {
  GenerateDigestDialog,
  type DigestGenerationParams,
} from "@/components/generation"
import type { DigestListItem, DigestStatus, DigestFilters } from "@/types"
import { formatUtcDay, parseUtc } from "@/lib/dates"

export const DigestsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "digests",
  component: DigestsPage,
})

/**
 * Status badge configuration
 */
const statusConfig: Record<
  string,
  { label: string; variant: "default" | "secondary" | "destructive" | "outline"; icon: React.ReactNode }
> = {
  PENDING: {
    label: "Pending",
    variant: "secondary",
    icon: <Clock className="h-3 w-3" />,
  },
  GENERATING: {
    label: "Generating",
    variant: "outline",
    icon: <Loader2 className="h-3 w-3 animate-spin" />,
  },
  COMPLETED: {
    label: "Completed",
    variant: "default",
    icon: <CheckCircle className="h-3 w-3" />,
  },
  FAILED: {
    label: "Failed",
    variant: "destructive",
    icon: <AlertCircle className="h-3 w-3" />,
  },
  PENDING_REVIEW: {
    label: "Pending Review",
    variant: "secondary",
    icon: <Eye className="h-3 w-3" />,
  },
  APPROVED: {
    label: "Approved",
    variant: "default",
    icon: <CheckCircle className="h-3 w-3" />,
  },
  REJECTED: {
    label: "Rejected",
    variant: "destructive",
    icon: <AlertCircle className="h-3 w-3" />,
  },
  DELIVERED: {
    label: "Delivered",
    variant: "default",
    icon: <CheckCircle className="h-3 w-3" />,
  },
}

function DigestsPage() {
  const [filters, setFilters] = useState<DigestFilters>({})
  const [searchValue, setSearchValue] = useState("")
  const [selectedDigestId, setSelectedDigestId] = useState<number | null>(null)
  const [showGenerateDialog, setShowGenerateDialog] = useState(false)

  const handleSort = (column: string, order: "asc" | "desc" | undefined) => {
    setFilters((prev) => ({
      ...prev,
      sort_by: order ? column : undefined,
      sort_order: order,
    }))
  }

  const { data: digests, isLoading, isError, error, refetch } = useDigests(filters)
  const { data: stats } = useDigestStats()
  const { data: selectedDigest, isLoading: isLoadingDigest } = useDigest(
    selectedDigestId ?? 0,
    { enabled: !!selectedDigestId }
  )
  const generateMutation = useGenerateDigest()
  const approveMutation = useApproveDigest()
  const rejectMutation = useRejectDigest()
  const { addOperation } = useBackgroundTasks()

  const handleGenerateDigest = (params: DigestGenerationParams) => {
    setShowGenerateDialog(false)

    generateMutation.mutate(
      {
        digest_type: params.digest_type,
        period_start: params.period_start,
        period_end: params.period_end,
        max_strategic_insights: params.max_strategic_insights,
        max_technical_developments: params.max_technical_developments,
        max_emerging_trends: params.max_emerging_trends,
        content_query: params.content_query,
      },
      {
        onSuccess: (operation) => { addOperation(operation); toast.success("Digest queued") },
        onError: (err) => {
          const errorMsg = err instanceof Error ? err.message : "Unknown error"
          toast.error(`Failed to generate digest: ${errorMsg}`)
        },
      }
    )
  }

  const handleApprove = (digestId: number) => {
    approveMutation.mutate(
      { digestId, reviewer: "user" },
      {
        onSuccess: () => {
          setSelectedDigestId(null)
          refetch()
        },
      }
    )
  }

  const handleReject = (digestId: number) => {
    rejectMutation.mutate(
      { digestId, reviewer: "user", reason: "Rejected via UI" },
      {
        onSuccess: () => {
          setSelectedDigestId(null)
          refetch()
        },
      }
    )
  }

  // Filter digests by search
  const filteredDigests = digests?.filter((digest) => {
    if (!searchValue) return true
    return digest.title?.toLowerCase().includes(searchValue.toLowerCase())
  })

  return (
    <PageContainer
      title="Digests"
      description="Daily and weekly aggregated reports for your audience"
      actions={
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => refetch()} disabled={isLoading}>
            <RefreshCw className={`mr-2 h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
          <Button onClick={() => setShowGenerateDialog(true)}>
            <Plus className="mr-2 h-4 w-4" />
            Generate Digest
          </Button>
        </div>
      }
    >
      {/* Stats cards */}
      {stats && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Total</CardDescription>
              <CardTitle className="text-2xl">{stats.total}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Pending Review</CardDescription>
              <CardTitle className="text-2xl">{stats.pending_review}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Approved</CardDescription>
              <CardTitle className="text-2xl">{stats.approved}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Delivered</CardDescription>
              <CardTitle className="text-2xl">{stats.delivered}</CardTitle>
            </CardHeader>
          </Card>
        </div>
      )}

      {/* Digest list */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <FileText className="h-5 w-5 text-muted-foreground" />
            <CardTitle className="text-base">Digest List</CardTitle>
          </div>
          <CardDescription>
            {digests?.length ?? 0} digests
          </CardDescription>
        </CardHeader>
        <CardContent>
          {/* Filter row */}
          <div className="mb-4 flex flex-col gap-4 md:flex-row">
            <div className="relative flex-1">
              <SearchInput
                placeholder="Search digests..."
                aria-label="Search digests"
                value={searchValue}
                onChange={(e) => setSearchValue(e.target.value)}
                onClear={() => setSearchValue("")}
              />
            </div>
            <Select
              value={filters.digest_type ?? "all"}
              onValueChange={(value) =>
                setFilters((prev) => ({
                  ...prev,
                  digest_type: value === "all" ? undefined : (value as "daily" | "weekly"),
                }))
              }
            >
              <SelectTrigger className="w-[140px]" aria-label="Filter by type">
                <SelectValue placeholder="Type" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Types</SelectItem>
                <SelectItem value="daily">Daily</SelectItem>
                <SelectItem value="weekly">Weekly</SelectItem>
              </SelectContent>
            </Select>
            <Select
              value={filters.status ?? "all"}
              onValueChange={(value) =>
                setFilters((prev) => ({
                  ...prev,
                  status: value === "all" ? undefined : (value as DigestStatus),
                }))
              }
            >
              <SelectTrigger className="w-[180px]" aria-label="Filter by status">
                <SelectValue placeholder="Status" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Status</SelectItem>
                <SelectItem value="PENDING_REVIEW">Pending Review</SelectItem>
                <SelectItem value="APPROVED">Approved</SelectItem>
                <SelectItem value="GENERATING">Generating</SelectItem>
                <SelectItem value="FAILED">Failed</SelectItem>
                <SelectItem value="DELIVERED">Delivered</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Table */}
          {isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : isError ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed">
              <div className="text-center">
                <AlertCircle className="mx-auto h-12 w-12 text-destructive/50" />
                <p className="mt-2 text-sm text-muted-foreground">
                  Error loading digests: {error?.message}
                </p>
                <Button className="mt-4" size="sm" onClick={() => refetch()}>
                  <RefreshCw className="mr-2 h-4 w-4" />
                  Retry
                </Button>
              </div>
            </div>
          ) : !filteredDigests?.length ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed">
              <div className="text-center">
                <FileText className="mx-auto h-12 w-12 text-muted-foreground/50" />
                <p className="mt-2 text-sm text-muted-foreground">
                  No digests found
                </p>
                <p className="text-xs text-muted-foreground">
                  Generate a daily or weekly digest to get started
                </p>
              </div>
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Title</TableHead>
                  <SortableTableHead
                    column="digest_type"
                    label="Type"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[100px]"
                  />
                  <SortableTableHead
                    column="period_start"
                    label="Period"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[200px]"
                  />
                  <TableHead className="w-[80px]">Sources</TableHead>
                  <SortableTableHead
                    column="status"
                    label="Status"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[150px]"
                  />
                  <SortableTableHead
                    column="created_at"
                    label="Created"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[130px]"
                  />
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredDigests.map((digest) => (
                  <DigestRow
                    key={digest.id}
                    digest={digest}
                    onView={() => setSelectedDigestId(digest.id)}
                  />
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <ReadingDialog
        open={!!selectedDigestId}
        onClose={() => setSelectedDigestId(null)}
        title={selectedDigest?.title ?? "Digest Details"}
        description={selectedDigest ? describeDigest(selectedDigest) : "Loading..."}
        pageLink={
          selectedDigest && (
            <OpenAsPageLink to="/digests/$id" id={selectedDigest.id} />
          )
        }
        footer={
          <>
            <Button variant="outline" onClick={() => setSelectedDigestId(null)}>
              Close
            </Button>
            {selectedDigestId && selectedDigest?.status === "PENDING_REVIEW" && (
              <>
                <Button
                  variant="destructive"
                  onClick={() => handleReject(selectedDigestId)}
                  disabled={rejectMutation.isPending}
                >
                  <ThumbsDown className="mr-2 h-4 w-4" />
                  Reject
                </Button>
                <Button
                  onClick={() => handleApprove(selectedDigestId)}
                  disabled={approveMutation.isPending}
                >
                  <ThumbsUp className="mr-2 h-4 w-4" />
                  Approve
                </Button>
              </>
            )}
          </>
        }
      >
        {isLoadingDigest ? (
          <div className="space-y-4 py-4">
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : (
          selectedDigest && <DigestReader digest={selectedDigest} />
        )}
      </ReadingDialog>

      {/* Generate digest dialog */}
      <GenerateDigestDialog
        open={showGenerateDialog}
        onOpenChange={setShowGenerateDialog}
        onGenerate={handleGenerateDigest}
        isGenerating={generateMutation.isPending}
      />
    </PageContainer>
  )
}

/**
 * Digest row component
 */
function DigestRow({
  digest,
  onView,
}: {
  digest: DigestListItem
  onView: () => void
}) {
  const status = statusConfig[digest.status] ?? {
    label: digest.status,
    variant: "outline" as const,
    icon: null,
  }

  return (
    <TableRow className="hover:bg-muted/50">
      <TableCell>
        <div className="flex items-start gap-2">
          {/* Action buttons on the left */}
          <div className="flex items-center gap-1 shrink-0 pt-0.5">
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={onView}
              title="View digest"
              aria-label="View digest"
            >
              <Eye className="h-4 w-4" />
            </Button>
            {(digest.status === "PENDING_REVIEW" || digest.status === "COMPLETED" || digest.status === "APPROVED") && (
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7"
                asChild
              >
                <Link
                  to="/review/digest/$id"
                  params={{ id: String(digest.id) }}
                  title="Review digest"
                  aria-label="Review digest"
                >
                  <FileSearch className="h-4 w-4" />
                </Link>
              </Button>
            )}
          </div>
          {/* Title - clickable to view */}
          <div
            className="flex-1 cursor-pointer"
            onClick={onView}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && onView()}
          >
            <div className="font-medium line-clamp-1">
              {digest.title ?? `Digest #${digest.id}`}
            </div>
            <div className="text-sm text-muted-foreground">
              {digest.model_used}
            </div>
          </div>
        </div>
      </TableCell>
      <TableCell>
        <Badge variant="outline" className="capitalize">
          {digest.digest_type}
        </Badge>
      </TableCell>
      <TableCell>
        <span className="text-sm text-muted-foreground">
          {digest.period_start && digest.period_end
            ? `${formatUtcDay(digest.period_start, "MMM d")} - ${formatUtcDay(digest.period_end, "MMM d")}`
            : "Unknown"}
        </span>
      </TableCell>
      <TableCell>
        <span className="text-sm text-muted-foreground">
          {digest.newsletter_count}
        </span>
      </TableCell>
      <TableCell>
        <Badge variant={status.variant} className="gap-1">
          {status.icon}
          {status.label}
        </Badge>
      </TableCell>
      <TableCell>
        <span className="text-sm text-muted-foreground">
          {digest.created_at
            ? formatDistanceToNow(parseUtc(digest.created_at), { addSuffix: true })
            : "Unknown"}
        </span>
      </TableCell>
    </TableRow>
  )
}
