/**
 * Route Tree Configuration
 *
 * This file defines the route tree structure for TanStack Router.
 * Using manual routing with createRoute (not file-based routing).
 */

import { Route as rootRoute } from "./routes/__root"
import { IndexRoute } from "./routes/index"
import { ContentsRoute } from "./routes/contents"
import { ContentRoute } from "./routes/content.$id"
import { IngestRoute } from "./routes/ingest"
import { SummariesRoute } from "./routes/summaries"
import { SummaryRoute } from "./routes/summary.$id"
import { ThemeListRoute } from "./routes/theme-list"
import { ArticleTypesRoute } from "./routes/article-types"
import { PublicationsRoute } from "./routes/publications"
import { ThemeMatchesRoute } from "./routes/theme-matches"
import { ThemeQuestionsRoute } from "./routes/theme-questions"
import { LinkQuestionsRoute } from "./routes/link-questions"
import { ThemesRoute } from "./routes/themes"
import { DigestsRoute } from "./routes/digests"
import { DigestRoute } from "./routes/digest.$id"
import { ScriptsRoute } from "./routes/scripts"
import { PodcastsRoute } from "./routes/podcasts"
import { AudioDigestsRoute } from "./routes/audio-digests"
import { ReviewRoute } from "./routes/review"
import { SummaryReviewRoute } from "./routes/review/summary.$id"
import { DigestReviewRoute } from "./routes/review/digest.$id"
import { ScriptReviewRoute } from "./routes/review/script.$id"
import { SettingsRoute } from "./routes/settings"
import { SettingsPromptsRoute } from "./routes/settings/prompts"
import { SettingsModelsRoute } from "./routes/settings/models"
import { SettingsSourcesRoute } from "./routes/settings/sources"
import { SettingsVoiceRoute } from "./routes/settings/voice"
import { SettingsNotificationsRoute } from "./routes/settings/notifications"
import { StatusRoute } from "./routes/status"
import { TaskHistoryRoute } from "./routes/task-history"
import { LoginRoute } from "./routes/login"

/**
 * Build the route tree by connecting children to root
 *
 * Review routes have nested children:
 * - /review (index)
 * - /review/summary/:id (summary review)
 * - /review/digest/:id (digest review)
 * - /review/script/:id (script review)
 *
 * Settings routes have nested children:
 * - /settings (redirects to /settings/prompts)
 * - /settings/prompts
 * - /settings/models
 * - /settings/sources
 * - /settings/voice
 * - /settings/notifications
 */
const ReviewRouteWithChildren = ReviewRoute.addChildren([
  SummaryReviewRoute,
  DigestReviewRoute,
  ScriptReviewRoute,
])

const SettingsRouteWithChildren = SettingsRoute.addChildren([
  SettingsPromptsRoute,
  SettingsModelsRoute,
  SettingsSourcesRoute,
  SettingsVoiceRoute,
  SettingsNotificationsRoute,
])

export const routeTree = rootRoute.addChildren([
  IndexRoute,
  ContentsRoute,
  ContentRoute,
  IngestRoute,
  SummariesRoute,
  SummaryRoute,
  ThemesRoute,
  ThemeListRoute,
  ArticleTypesRoute,
  PublicationsRoute,
  ThemeMatchesRoute,
  ThemeQuestionsRoute,
  LinkQuestionsRoute,
  DigestsRoute,
  DigestRoute,
  ScriptsRoute,
  PodcastsRoute,
  AudioDigestsRoute,
  ReviewRouteWithChildren,
  TaskHistoryRoute,
  SettingsRouteWithChildren,
  StatusRoute,
  LoginRoute,
])

/**
 * Export root route for child routes to reference
 */
export { rootRoute }
