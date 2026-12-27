/**
 * API Mocks
 *
 * Centralized route interception for all /api/v1/* endpoints.
 * Uses Playwright's page.route() to intercept network requests
 * and return deterministic mock data.
 *
 * Usage:
 *   const mocks = new ApiMocks(page)
 *   await mocks.mockAllDefaults()  // Mock everything with realistic data
 *   await mocks.mockAllEmpty()     // Mock everything with empty responses
 *   await mocks.mockAllErrors()    // Mock everything with 500 errors
 */

import type { Page } from "@playwright/test"
import * as mockData from "./mock-data"

export class ApiMocks {
  constructor(private page: Page) {}

  // ─── Convenience Methods ─────────────────────────────────

  /** Mock all endpoints with realistic default data */
  async mockAllDefaults(): Promise<void> {
    await Promise.all([
      this.mockContents(),
      this.mockContentStats(),
      this.mockSummaries(),
      this.mockSummaryStats(),
      this.mockDigests(),
      this.mockDigestStats(),
      this.mockScripts(),
      this.mockScriptStats(),
      this.mockPodcasts(),
      this.mockPodcastStats(),
      this.mockAudioDigests(),
      this.mockAudioDigestStats(),
      this.mockThemes(),
      this.mockJobHistory(),
      this.mockChatConfig(),
      this.mockSystemHealth(),
      this.mockPrompts(),
      this.mockModelSettings(),
      this.mockVoiceSettings(),
      this.mockVoiceCleanup(),
      this.mockConnectionStatus(),
      this.mockSources(),
      this.mockOperations(),
      this.mockNotificationStream(),
      this.mockNotificationEvents(),
      this.mockNotificationUnreadCount(),
      this.mockNotificationPreferences(),
    ])
  }

  /** Mock all endpoints with empty responses */
  async mockAllEmpty(): Promise<void> {
    await Promise.all([
      this.mockContentsEmpty(),
      this.mockContentStatsEmpty(),
      this.mockSummariesEmpty(),
      this.mockSummaryStatsEmpty(),
      this.mockDigestsEmpty(),
      this.mockDigestStatsEmpty(),
      this.mockScriptsEmpty(),
      this.mockScriptStatsEmpty(),
      this.mockPodcastsEmpty(),
      this.mockPodcastStatsEmpty(),
      this.mockAudioDigestsEmpty(),
      this.mockAudioDigestStatsEmpty(),
      this.mockThemesEmpty(),
      this.mockJobHistoryEmpty(),
      this.mockChatConfig(),
      this.mockSystemHealth(),
      this.mockPromptsEmpty(),
      this.mockModelSettingsEmpty(),
      this.mockVoiceSettings(),
      this.mockVoiceCleanup(),
      this.mockConnectionStatus(),
      this.mockSourcesEmpty(),
      this.mockOperations(),
      this.mockNotificationStream(),
      this.mockNotificationEventsEmpty(),
      this.mockNotificationUnreadCountEmpty(),
      this.mockNotificationPreferences(),
    ])
  }

  /** Mock all endpoints with 500 error responses */
  async mockAllErrors(): Promise<void> {
    await this.page.route("**/api/v1/**", (route) => {
      return route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({
          message: "Internal server error",
          code: "INTERNAL_ERROR",
        }),
      })
    })
  }

  // ─── Content Endpoints ───────────────────────────────────

  async mockContents(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/contents?*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createContentListResponse()),
      })
    )
    // Also match without query params
    await this.page.route("**/api/v1/contents", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createContentListResponse()),
      })
    })
  }

  async mockContentsEmpty(): Promise<void> {
    await this.mockContents(mockData.createEmptyContentListResponse())
  }

  async mockContentDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/contents/*", (route) => {
      const url = route.request().url()
      // Skip if this is a sub-resource like /contents/stats
      if (
        url.includes("/stats") ||
        url.includes("/duplicates") ||
        url.includes("/ingest") ||
        url.includes("/summarize")
      ) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createContent()),
      })
    })
  }

  async mockContentStats(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/contents/stats", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createContentStats()),
      })
    )
  }

  async mockContentStatsEmpty(): Promise<void> {
    await this.mockContentStats({
      total: 0,
      by_status: {
        pending: 0,
        parsing: 0,
        parsed: 0,
        processing: 0,
        completed: 0,
        failed: 0,
      },
      by_source: {
        gmail: 0,
        rss: 0,
        file_upload: 0,
        youtube: 0,
        manual: 0,
        webpage: 0,
        other: 0,
      },
      pending_count: 0,
      completed_count: 0,
      failed_count: 0,
      needs_summarization_count: 0,
    })
  }

  async mockContentQueryPreview(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/contents/query/preview*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createContentQueryPreview()),
      })
    )
  }

  async mockContentQueryPreviewEmpty(): Promise<void> {
    await this.mockContentQueryPreview(mockData.createEmptyContentQueryPreview())
  }

  async mockIngestContents(): Promise<void> {
    await this.page.route("**/api/v1/contents/ingest", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          mockData.createTaskResponse({ message: "Ingestion started" })
        ),
      })
    )
  }

  // ─── Summary Endpoints ───────────────────────────────────

  async mockSummaries(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/summaries?*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createSummaryListResponse()),
      })
    )
    await this.page.route("**/api/v1/summaries", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createSummaryListResponse()),
      })
    })
  }

  async mockSummariesEmpty(): Promise<void> {
    await this.mockSummaries(mockData.createEmptyPaginatedResponse())
  }

  async mockSummaryDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/summaries/by-content/*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createSummary()),
      })
    )
    await this.page.route("**/api/v1/summaries/*", (route) => {
      const url = route.request().url()
      if (url.includes("/stats") || url.includes("/navigation")) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createSummary()),
      })
    })
  }

  async mockSummaryStats(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/summaries/stats", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? { total: 25, by_model: { "claude-haiku-4-5": 20, "claude-sonnet-4-5": 5 } }
        ),
      })
    )
  }

  async mockSummaryStatsEmpty(): Promise<void> {
    await this.mockSummaryStats({ total: 0, by_model: {} })
  }

  async mockSummarizeContents(): Promise<void> {
    await this.page.route("**/api/v1/contents/summarize", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          mockData.createTaskResponse({ message: "Summarization started" })
        ),
      })
    )
  }

  // ─── Digest Endpoints ────────────────────────────────────

  async mockDigests(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/digests/?*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [
            mockData.createDigestListItem({ id: 1, status: "COMPLETED" }),
            mockData.createDigestListItem({
              id: 2,
              status: "PENDING_REVIEW",
              title: "Weekly AI Digest - Jan 8-14",
              digest_type: "weekly",
            }),
          ]
        ),
      })
    )
    await this.page.route("**/api/v1/digests/", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [
            mockData.createDigestListItem({ id: 1, status: "COMPLETED" }),
            mockData.createDigestListItem({
              id: 2,
              status: "PENDING_REVIEW",
              title: "Weekly AI Digest - Jan 8-14",
              digest_type: "weekly",
            }),
          ]
        ),
      })
    })
  }

  async mockDigestsEmpty(): Promise<void> {
    await this.mockDigests([])
  }

  async mockDigestDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/digests/*", (route) => {
      const url = route.request().url()
      if (
        url.includes("/stats") ||
        url.includes("/generate") ||
        url.includes("/review") ||
        url.includes("/approve") ||
        url.includes("/reject") ||
        url.includes("/sections") ||
        url.includes("/sources") ||
        url.includes("/navigation") ||
        url.includes("/audio") ||
        url.endsWith("/digests/")
      ) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createDigestDetail()),
      })
    })
  }

  async mockDigestStats(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/digests/statistics", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createDigestStatistics()),
      })
    )
  }

  async mockDigestStatsEmpty(): Promise<void> {
    await this.mockDigestStats({
      total: 0,
      pending: 0,
      generating: 0,
      completed: 0,
      pending_review: 0,
      approved: 0,
      delivered: 0,
      by_type: {},
    })
  }

  async mockGenerateDigest(): Promise<void> {
    await this.page.route("**/api/v1/digests/generate", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "processing",
          message: "Digest generation started",
          period_start: "2025-01-15T00:00:00Z",
          period_end: "2025-01-15T23:59:59Z",
        }),
      })
    )
  }

  // ─── Script Endpoints ────────────────────────────────────

  async mockScripts(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/scripts/?*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [
            mockData.createScriptListItem({ id: 1 }),
            mockData.createScriptListItem({
              id: 2,
              title: "Data Engineering Roundup",
              status: "script_approved",
            }),
          ]
        ),
      })
    )
    await this.page.route("**/api/v1/scripts/", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [
            mockData.createScriptListItem({ id: 1 }),
            mockData.createScriptListItem({
              id: 2,
              title: "Data Engineering Roundup",
              status: "script_approved",
            }),
          ]
        ),
      })
    })
  }

  async mockScriptsEmpty(): Promise<void> {
    await this.mockScripts([])
  }

  async mockScriptDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/scripts/*", (route) => {
      const url = route.request().url()
      if (
        url.includes("/stats") ||
        url.includes("/generate") ||
        url.includes("/review") ||
        url.includes("/approve") ||
        url.includes("/reject") ||
        url.includes("/pending") ||
        url.includes("/approved") ||
        url.includes("/sections") ||
        url.includes("/navigation") ||
        url.endsWith("/scripts/")
      ) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createScriptDetail()),
      })
    })
  }

  async mockScriptStats(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/scripts/statistics", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createScriptReviewStatistics()),
      })
    )
  }

  async mockScriptStatsEmpty(): Promise<void> {
    await this.mockScriptStats({
      pending_review: 0,
      revision_requested: 0,
      approved_ready_for_audio: 0,
      completed_with_audio: 0,
      failed_rejected: 0,
      total: 0,
    })
  }

  async mockPendingScripts(): Promise<void> {
    await this.page.route("**/api/v1/scripts/pending-review", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          mockData.createScriptListItem({
            id: 1,
            status: "script_pending_review",
          }),
        ]),
      })
    )
  }

  async mockApprovedScripts(): Promise<void> {
    await this.page.route("**/api/v1/scripts/approved", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockData.createApprovedScripts()),
      })
    )
  }

  // ─── Podcast Endpoints ───────────────────────────────────

  async mockPodcasts(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/podcasts/?*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [mockData.createPodcastListItem({ id: 1 })]
        ),
      })
    )
    await this.page.route("**/api/v1/podcasts/", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [mockData.createPodcastListItem({ id: 1 })]
        ),
      })
    })
  }

  async mockPodcastsEmpty(): Promise<void> {
    await this.mockPodcasts([])
  }

  async mockPodcastDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/podcasts/*", (route) => {
      const url = route.request().url()
      if (
        url.includes("/stats") ||
        url.includes("/generate") ||
        url.includes("/audio") ||
        url.endsWith("/podcasts/")
      ) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createPodcastDetail()),
      })
    })
  }

  async mockPodcastStats(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/podcasts/statistics", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createPodcastStatistics()),
      })
    )
  }

  async mockPodcastStatsEmpty(): Promise<void> {
    await this.mockPodcastStats({
      total: 0,
      generating: 0,
      completed: 0,
      failed: 0,
      total_duration_seconds: 0,
      by_voice_provider: {},
    })
  }

  // ─── Audio Digest Endpoints ──────────────────────────────

  async mockAudioDigests(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/audio-digests/?*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [mockData.createAudioDigestListItem({ id: 1 })]
        ),
      })
    )
    await this.page.route("**/api/v1/audio-digests/", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [mockData.createAudioDigestListItem({ id: 1 })]
        ),
      })
    })
    // Also match /audio-digests without trailing slash
    await this.page.route("**/api/v1/audio-digests", (route) => {
      if (route.request().url().includes("?")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? [mockData.createAudioDigestListItem({ id: 1 })]
        ),
      })
    })
  }

  async mockAudioDigestsEmpty(): Promise<void> {
    await this.mockAudioDigests([])
  }

  async mockAudioDigestDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/audio-digests/*", (route) => {
      const url = route.request().url()
      if (
        url.includes("/stats") ||
        url.includes("/stream") ||
        url.endsWith("/audio-digests/")
      ) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createAudioDigestDetail()),
      })
    })
  }

  async mockAudioDigestStats(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/audio-digests/statistics", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createAudioDigestStatistics()),
      })
    )
  }

  async mockAudioDigestStatsEmpty(): Promise<void> {
    await this.mockAudioDigestStats({
      total: 0,
      generating: 0,
      completed: 0,
      failed: 0,
      total_duration_seconds: 0,
      by_voice: {},
      by_provider: {},
    })
  }

  async mockAvailableDigests(): Promise<void> {
    await this.page.route("**/api/v1/audio-digests/available-digests*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockData.createAvailableDigests()),
      })
    )
  }

  // ─── Theme Endpoints ─────────────────────────────────────

  async mockThemes(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/themes/latest", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createThemeAnalysisResult()),
      })
    )
    // List endpoint: GET /api/v1/themes?limit=...&offset=...
    await this.page.route(/\/api\/v1\/themes(\?|$)/, (route) => {
      const url = route.request().url()
      // Don't intercept sub-paths like /themes/latest or /themes/analyze
      if (/\/themes\/(latest|analyze|analysis)/.test(url)) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: 1,
            status: "completed",
            analysis_date: "2025-01-16T00:00:00Z",
            start_date: "2025-01-01T00:00:00Z",
            end_date: "2025-01-15T23:59:59Z",
            total_themes: 3,
            content_count: 25,
            created_at: "2025-01-16T00:05:00Z",
          },
        ]),
      })
    })
  }

  async mockThemesEmpty(): Promise<void> {
    await this.page.route("**/api/v1/themes/latest", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ message: "No analysis found" }),
      })
    )
    // List endpoint: GET /api/v1/themes?limit=...&offset=...
    await this.page.route(/\/api\/v1\/themes(\?|$)/, (route) => {
      const url = route.request().url()
      if (/\/themes\/(latest|analyze|analysis)/.test(url)) {
        return route.fallback()
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      })
    })
  }

  async mockAnalyzeThemes(): Promise<void> {
    await this.page.route("**/api/v1/themes/analyze", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          mockData.createTaskResponse({ message: "Analysis started" })
        ),
      })
    )
  }

  // ─── Job History Endpoints ──────────────────────────────

  async mockJobHistory(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/jobs/history*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createJobHistoryResponse()),
      })
    )
  }

  async mockJobHistoryEmpty(): Promise<void> {
    await this.mockJobHistory(
      mockData.createJobHistoryResponse({
        data: [],
        pagination: { page: 1, page_size: 20, total: 0 },
      })
    )
  }

  // ─── Chat Endpoints ──────────────────────────────────────

  async mockChatConfig(): Promise<void> {
    await this.page.route("**/api/v1/chat/config", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockData.createChatConfig()),
      })
    )
  }

  // ─── System Endpoints ────────────────────────────────────

  async mockSystemHealth(): Promise<void> {
    await this.page.route("**/api/v1/health", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "healthy", version: "1.0.0" }),
      })
    )
  }

  // ─── Prompt Endpoints ───────────────────────────────────

  async mockPrompts(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/settings/prompts", (route) => {
      if (route.request().url().includes("/prompts/")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createPromptListResponse()),
      })
    })
  }

  async mockPromptsEmpty(): Promise<void> {
    await this.mockPrompts(mockData.createEmptyPromptListResponse())
  }

  async mockPromptDetail(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/settings/prompts/*", (route) => {
      const url = route.request().url()
      if (url.includes("/test")) return route.fallback()
      const method = route.request().method()
      if (method === "GET") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(data ?? mockData.createPromptInfo()),
        })
      }
      return route.fallback()
    })
  }

  async mockPromptUpdate(): Promise<void> {
    await this.page.route("**/api/v1/settings/prompts/*", (route) => {
      const method = route.request().method()
      if (method === "PUT") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(mockData.createPromptUpdateResponse()),
        })
      }
      if (method === "DELETE") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(
            mockData.createPromptUpdateResponse({
              has_override: false,
              version: null,
            })
          ),
        })
      }
      return route.fallback()
    })
  }

  async mockPromptTest(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/settings/prompts/*/test", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createPromptTestResponse()),
      })
    )
  }

  // ─── Source Management Endpoints ────────────────────────

  async mockSources(
    initial = mockData.createSourcesOverview(),
    failures: Partial<Record<"add" | "toggle" | "delete", { status: number; detail: string }>> = {}
  ): Promise<void> {
    let sources = initial.sources.map((source) => ({ ...source }))

    await this.page.route(/\/api\/v1\/sources(?:\/[^?]*)?(?:\?.*)?/, async (route) => {
      const request = route.request()
      const method = request.method()
      const path = new URL(request.url()).pathname
      const operation = method === "POST" ? "add" : method === "PATCH" ? "toggle" : method === "DELETE" ? "delete" : null
      const failure = operation ? failures[operation] : undefined

      if (failure) {
        return route.fulfill({
          status: failure.status,
          contentType: "application/json",
          body: JSON.stringify({ detail: failure.detail }),
        })
      }

      if (method === "GET" && path.endsWith("/sources")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            ...initial,
            sources,
            total_sources: sources.length,
            enabled_sources: sources.filter((source) => source.enabled).length,
          }),
        })
      }

      if (method === "POST" && path.endsWith("/sources")) {
        const body = request.postDataJSON() as { config: Record<string, unknown> }
        const type = String(body.config.type)
        const sourceKey = type === "readwise" ? "readwise:reader" : type + ":browser-test"
        sources = sources.filter((source) => source.source_key !== sourceKey)
        sources.push(mockData.createSourceInfo({
          type,
          name: type === "readwise" ? "Readwise Reader" : type,
          url: type,
          enabled: true,
          origin: "db",
          source_key: sourceKey,
        }))
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ source_key: sourceKey, version: 1, origin: "db", enabled: true }),
        })
      }

      const key = decodeURIComponent(path.slice(path.lastIndexOf("/") + 1))
      const source = sources.find((candidate) => candidate.source_key === key)
      if (!source) {
        return route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Source override not found" }),
        })
      }

      if (method === "PATCH") {
        const { enabled } = request.postDataJSON() as { enabled: boolean }
        source.enabled = enabled
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ source_key: key, version: 2, origin: "db", enabled }),
        })
      }

      if (method === "DELETE") {
        sources = sources.filter((candidate) => candidate.source_key !== key)
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ source_key: key, deleted: true }),
        })
      }

      return route.fallback()
    })
  }

  async mockSourcesEmpty(): Promise<void> {
    await this.mockSources(mockData.createSourcesOverview({ sources: [], counts: {} }))
  }

  async mockOperations(): Promise<void> {
    await this.page.route("**/api/v1/operations?*", (route) => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ data: [], next_cursor: null }),
    }))
  }

  async mockNotificationStream(): Promise<void> {
    await this.page.route("**/api/v1/notifications/stream", (route) => route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: ": deterministic test stream\n\n",
    }))
  }

  // ─── Model Settings Endpoints ───────────────────────────

  async mockModelSettings(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/settings/models", (route) => {
      if (route.request().url().includes("/models/")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createModelSettingsResponse()),
      })
    })
  }

  async mockModelSettingsEmpty(): Promise<void> {
    await this.mockModelSettings(mockData.createEmptyModelSettingsResponse())
  }

  async mockModelUpdate(): Promise<void> {
    await this.page.route("**/api/v1/settings/models/*", (route) => {
      const method = route.request().method()
      if (method === "PUT") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ step: "summarization", model_id: "claude-sonnet-4-5", source: "db" }),
        })
      }
      if (method === "DELETE") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ step: "summarization", model_id: "claude-haiku-4-5", source: "default" }),
        })
      }
      return route.fallback()
    })
  }

  // ─── Voice Settings Endpoints ───────────────────────────

  async mockVoiceSettings(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/settings/voice", (route) => {
      if (route.request().url().includes("/voice/")) return route.fallback()
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createVoiceSettingsResponse()),
      })
    })
  }

  async mockVoiceUpdate(): Promise<void> {
    await this.page.route("**/api/v1/settings/voice/*", (route) => {
      const method = route.request().method()
      if (method === "PUT") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ field: "provider", value: "elevenlabs", source: "db" }),
        })
      }
      if (method === "DELETE") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ field: "provider", value: "openai", source: "default" }),
        })
      }
      return route.fallback()
    })
  }

  // ─── Voice Cleanup Endpoint ─────────────────────────────

  async mockVoiceCleanup(): Promise<void> {
    await this.page.route("**/api/v1/voice/cleanup*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ cleaned_text: "Cleaned up text." }),
      })
    )
  }

  // ─── Connection Status Endpoints ────────────────────────

  async mockConnectionStatus(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/settings/connections*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createConnectionStatusResponse()),
      })
    )
  }

  // ─── Auth Endpoints ─────────────────────────────────────

  async mockSessionAuthenticated(): Promise<void> {
    await this.page.route("**/api/v1/auth/session*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          mockData.createSessionResponse({ authenticated: true })
        ),
      })
    )
  }

  async mockSessionUnauthenticated(): Promise<void> {
    await this.page.route("**/api/v1/auth/session*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          mockData.createSessionResponse({ authenticated: false })
        ),
      })
    )
  }

  async mockLoginSuccess(): Promise<void> {
    await this.page.route("**/api/v1/auth/login*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockData.createLoginSuccessResponse()),
      })
    )
  }

  async mockLoginFailure(): Promise<void> {
    await this.page.route("**/api/v1/auth/login*", (route) =>
      route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify(mockData.createLoginFailureResponse()),
      })
    )
  }

  async mockLoginRateLimited(): Promise<void> {
    await this.page.route("**/api/v1/auth/login*", (route) =>
      route.fulfill({
        status: 429,
        contentType: "application/json",
        body: JSON.stringify(mockData.createLoginRateLimitedResponse()),
      })
    )
  }

  // ─── Notification Endpoints ─────────────────────────────

  async mockNotificationEvents(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/notifications/events*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          data ?? mockData.createNotificationEventListResponse()
        ),
      })
    )
  }

  async mockNotificationEventsEmpty(): Promise<void> {
    await this.mockNotificationEvents(
      mockData.createEmptyNotificationEventListResponse()
    )
  }

  async mockNotificationUnreadCount(data?: unknown): Promise<void> {
    await this.page.route("**/api/v1/notifications/unread-count*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data ?? mockData.createUnreadCountResponse()),
      })
    )
  }

  async mockNotificationUnreadCountEmpty(): Promise<void> {
    await this.mockNotificationUnreadCount(
      mockData.createEmptyUnreadCountResponse()
    )
  }

  async mockNotificationPreferences(data?: unknown): Promise<void> {
    await this.page.route(
      "**/api/v1/settings/notifications*",
      (route) =>
        route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(
            data ?? mockData.createNotificationPreferencesResponse()
          ),
        })
    )
  }

  async mockNotificationPreferencesEmpty(): Promise<void> {
    await this.mockNotificationPreferences(
      mockData.createEmptyNotificationPreferencesResponse()
    )
  }

  async mockNotificationMarkRead(): Promise<void> {
    await this.page.route(
      "**/api/v1/notifications/events/*/read*",
      (route) =>
        route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ status: "ok" }),
        })
    )
  }

  async mockNotificationMarkAllRead(): Promise<void> {
    await this.page.route(
      "**/api/v1/notifications/events/read-all*",
      (route) =>
        route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ status: "ok", marked_read: 2 }),
        })
    )
  }

  // ─── Delayed Response Helper ─────────────────────────────

  /** Mock an endpoint with a delayed response (for loading state tests) */
  async mockWithDelay(
    pattern: string,
    data: unknown,
    delayMs: number
  ): Promise<void> {
    await this.page.route(pattern, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, delayMs))
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(data),
      })
    })
  }

  /** Mock an endpoint with a specific error */
  async mockWithError(
    pattern: string,
    status: number,
    message: string
  ): Promise<void> {
    await this.page.route(pattern, (route) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify({ message, code: `ERROR_${status}` }),
      })
    )
  }
}
