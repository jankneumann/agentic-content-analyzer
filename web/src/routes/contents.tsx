/**
 * Contents Page
 *
 * Displays a list of unified content with filtering and search.
 * The Content model unifies newsletters, documents, and other sources.
 * Allows triggering new ingestion from Gmail, RSS feeds, or YouTube.
 *
 * Route: /contents
 */

import { useState } from "react"
import { createRoute, useNavigate } from "@tanstack/react-router"
import {
  FileText,
  RefreshCw,
  AlertCircle,
  Loader2,
  FileSearch,
  Eye,
  Plus,
} from "lucide-react"
import { formatDistanceToNow } from "date-fns"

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
  TableHeader,
  TableRow,
  SortableTableHead,
} from "@/components/ui/table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { Skeleton } from "@/components/ui/skeleton"
import {
  ContentReader,
  OpenAsPageLink,
  ReadingDialog,
} from "@/components/reading"
import { useContents, useContent, useContentStats } from "@/hooks/use-contents"
import { getContentSourceDisplay } from "@/lib/content-source-display"
import { CONTENT_STATUS_DISPLAY } from "@/lib/content-status-display"
import type { ContentStatus, ContentSource, ContentFilters } from "@/types"
import { parseUtc } from "@/lib/dates"

/**
 * Route definition
 */
export const ContentsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "contents",
  component: ContentsPage,
})

/**
 * Contents page component
 */
function ContentsPage() {
  const [filters, setFilters] = useState<ContentFilters>({
    page: 1,
    page_size: 20,
  })
  const [searchValue, setSearchValue] = useState("")
  const [selectedContentId, setSelectedContentId] = useState<number | null>(null)

  const { data, isLoading, isError, error, refetch } = useContents(filters)
  const { data: stats } = useContentStats()
  const navigate = useNavigate()

  // Fetch selected content details
  const { data: selectedContent, isLoading: isLoadingContent } = useContent(
    selectedContentId ?? 0,
    { enabled: !!selectedContentId }
  )

  const handleSearch = (value: string) => {
    setSearchValue(value)
    setFilters((prev) => ({ ...prev, search: value || undefined, page: 1 }))
  }

  const handleStatusFilter = (value: string) => {
    setFilters((prev) => ({
      ...prev,
      status: value === "all" ? undefined : (value as ContentStatus),
      page: 1,
    }))
  }

  const handleSourceFilter = (value: string) => {
    setFilters((prev) => ({
      ...prev,
      source_type: value === "all" ? undefined : (value as ContentSource),
      page: 1,
    }))
  }

  const handleSort = (column: string, order: "asc" | "desc" | undefined) => {
    setFilters((prev) => ({
      ...prev,
      sort_by: order ? column : undefined,
      sort_order: order,
      page: 1, // Reset to first page when sort changes
    }))
  }

  return (
    <PageContainer
      title="Contents"
      description="Unified content from Gmail, RSS feeds, YouTube, and uploads"
      actions={
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => refetch()} disabled={isLoading}>
            <RefreshCw className={`mr-2 h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
          <Button onClick={() => navigate({ to: "/ingest" })}>
            <Plus className="mr-2 h-4 w-4" />
            Ingest New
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
              <CardDescription>Pending</CardDescription>
              <CardTitle className="text-2xl">{stats.pending_count}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Completed</CardDescription>
              <CardTitle className="text-2xl">{stats.completed_count}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Failed</CardDescription>
              <CardTitle className="text-2xl">{stats.failed_count}</CardTitle>
            </CardHeader>
          </Card>
        </div>
      )}

      {/* Filters */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <FileText className="h-5 w-5 text-muted-foreground" />
            <CardTitle className="text-base">Content List</CardTitle>
          </div>
          <CardDescription>
            {data?.total ?? 0} content items found
          </CardDescription>
        </CardHeader>
        <CardContent>
          {/* Filter row */}
          <div className="mb-4 flex flex-col gap-4 md:flex-row">
            <div className="relative flex-1">
              <SearchInput
                placeholder="Search contents..."
                value={searchValue}
                onChange={(e) => handleSearch(e.target.value)}
                onClear={() => handleSearch("")}
              />
            </div>
            <Select
              value={filters.status ?? "all"}
              onValueChange={handleStatusFilter}
            >
              <SelectTrigger className="w-[150px]">
                <SelectValue placeholder="Status" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Status</SelectItem>
                <SelectItem value="pending">Pending</SelectItem>
                <SelectItem value="parsing">Parsing</SelectItem>
                <SelectItem value="parsed">Parsed</SelectItem>
                <SelectItem value="processing">Processing</SelectItem>
                <SelectItem value="completed">Completed</SelectItem>
                <SelectItem value="failed">Failed</SelectItem>
              </SelectContent>
            </Select>
            <Select
              value={filters.source_type ?? "all"}
              onValueChange={handleSourceFilter}
            >
              <SelectTrigger className="w-[150px]">
                <SelectValue placeholder="Source" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Sources</SelectItem>
                <SelectItem value="gmail">Gmail</SelectItem>
                <SelectItem value="rss">RSS</SelectItem>
                <SelectItem value="youtube">YouTube</SelectItem>
                <SelectItem value="file_upload">File Upload</SelectItem>
                <SelectItem value="manual">Manual</SelectItem>
                <SelectItem value="readwise">Readwise</SelectItem>
                <SelectItem value="obsidian">Obsidian</SelectItem>
                <SelectItem value="x_bookmarks">X Bookmarks</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Table */}
          {isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : isError ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed">
              <div className="text-center">
                <AlertCircle className="mx-auto h-12 w-12 text-destructive/50" />
                <p className="mt-2 text-sm text-muted-foreground">
                  Error loading contents: {error?.message}
                </p>
                <Button className="mt-4" size="sm" onClick={() => refetch()}>
                  <RefreshCw className="mr-2 h-4 w-4" />
                  Retry
                </Button>
              </div>
            </div>
          ) : data?.items.length === 0 ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed">
              <div className="text-center">
                <FileText className="mx-auto h-12 w-12 text-muted-foreground/50" />
                <p className="mt-2 text-sm text-muted-foreground">
                  No contents found
                </p>
                <Button
                  className="mt-4"
                  size="sm"
                  onClick={() => navigate({ to: "/ingest" })}
                >
                  <Plus className="mr-2 h-4 w-4" />
                  Ingest Content
                </Button>
              </div>
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <SortableTableHead
                    column="title"
                    label="Title"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                  />
                  <SortableTableHead
                    column="source_type"
                    label="Source"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[120px]"
                  />
                  <SortableTableHead
                    column="publication"
                    label="Publication"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[150px]"
                  />
                  <SortableTableHead
                    column="status"
                    label="Status"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[120px]"
                  />
                  <SortableTableHead
                    column="published_date"
                    label="Published"
                    currentSort={filters.sort_by}
                    currentOrder={filters.sort_order}
                    onSort={handleSort}
                    className="w-[150px]"
                  />
                </TableRow>
              </TableHeader>
              <TableBody>
                {data?.items.map((content) => {
                  const status = CONTENT_STATUS_DISPLAY[content.status]
                  const source = getContentSourceDisplay(content.source_type)
                  return (
                    <TableRow key={content.id} className="hover:bg-muted/50">
                      <TableCell>
                        <div className="flex items-start gap-2">
                          {/* Action buttons on the left */}
                          <div className="flex items-center gap-1 shrink-0 pt-0.5">
                            <Tooltip>
                              <TooltipTrigger asChild>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="h-7 w-7"
                                  onClick={() => setSelectedContentId(content.id)}
                                  aria-label="View content"
                                >
                                  <Eye className="h-4 w-4" />
                                </Button>
                              </TooltipTrigger>
                              <TooltipContent>View content</TooltipContent>
                            </Tooltip>
                            {content.status === "completed" && (
                              <Tooltip>
                                <TooltipTrigger asChild>
                                  <Button
                                    variant="ghost"
                                    size="icon"
                                    className="h-7 w-7"
                                    onClick={() =>
                                      navigate({
                                        to: "/review/summary/$id",
                                        params: { id: String(content.id) },
                                        search: { source: "content" },
                                      })
                                    }
                                    aria-label="Review summary"
                                  >
                                    <FileSearch className="h-4 w-4" />
                                  </Button>
                                </TooltipTrigger>
                                <TooltipContent>Review summary</TooltipContent>
                              </Tooltip>
                            )}
                          </div>
                          {/* Title - clickable to view content */}
                          <div
                            className="flex-1 cursor-pointer"
                            onClick={() => setSelectedContentId(content.id)}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(e) => e.key === "Enter" && setSelectedContentId(content.id)}
                          >
                            <div className="font-medium line-clamp-1">
                              <span className="text-muted-foreground font-normal">[{content.id}]</span>{" "}
                              {content.title}
                            </div>
                          </div>
                        </div>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline" className="gap-1">
                          {source.icon}
                          {source.label}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <span className="text-sm text-muted-foreground">
                          {content.publication ?? "-"}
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
                          {content.published_date
                            ? formatDistanceToNow(parseUtc(content.published_date), {
                                addSuffix: true,
                              })
                            : "Unknown"}
                        </span>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          )}

          {/* Pagination */}
          {data && data.total > (data.page_size ?? 20) && (
            <div className="mt-4 flex items-center justify-between">
              <p className="text-sm text-muted-foreground">
                Page {data.page} of {Math.ceil(data.total / (data.page_size ?? 20))}
                {" "}({data.total} items)
              </p>
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!data.has_prev}
                  onClick={() =>
                    setFilters((prev) => ({
                      ...prev,
                      page: (prev.page ?? 1) - 1,
                    }))
                  }
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!data.has_next}
                  onClick={() =>
                    setFilters((prev) => ({
                      ...prev,
                      page: (prev.page ?? 1) + 1,
                    }))
                  }
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      <ReadingDialog
        open={!!selectedContentId}
        onClose={() => setSelectedContentId(null)}
        title={selectedContent?.title ?? "Content Details"}
        description="Article as it was collected"
        pageLink={
          selectedContent && (
            <OpenAsPageLink to="/contents/$id" id={selectedContent.id} />
          )
        }
      >
        {isLoadingContent ? (
          <div className="flex justify-center py-8">
            <Loader2 className="text-muted-foreground h-8 w-8 animate-spin" />
          </div>
        ) : selectedContent ? (
          <ContentReader content={selectedContent} />
        ) : (
          <p className="text-muted-foreground py-8 text-center">
            Content not found
          </p>
        )}
      </ReadingDialog>

    </PageContainer>
  )
}
