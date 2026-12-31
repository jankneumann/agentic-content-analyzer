/**
 * Type Exports
 *
 * Central export point for all TypeScript types.
 * Import types from here for cleaner imports:
 *
 * @example
 * import { Content, Digest, PodcastScript } from '@/types'
 */

// Content types (unified content model)
export type {
  ContentSource,
  ContentStatus,
  Content,
  ContentListItem,
  ContentListResponse,
  ContentFilters,
  ContentStats,
  ContentCreateRequest,
  ContentDuplicateInfo,
} from "./content"

// Summary types
export type {
  Summary,
  SummaryListItem,
  SummaryPoint,
  SummaryStructure,
  SummarizeRequest,
  SummarizeResponse,
  SummarizationProgress,
  SummaryFilters,
} from "./summary"

// Theme types
export type {
  ThemeCategory,
  ThemeTrend,
  Entity,
  Relationship,
  Theme,
  ThemeAnalysis,
  GraphData,
  GraphNode,
  GraphLink,
  AnalyzeThemesRequest,
  ThemeAnalysisFilters,
  ThemeData,
  ThemeAnalysisResult,
} from "./theme"

// Digest types
export type {
  DigestType,
  DigestStatus,
  DigestSource,
  DigestSection,
  ActionableRecommendations,
  RevisionEntry,
  Digest,
  DigestDetail,
  DigestListItem,
  DigestStatistics,
  GenerateDigestRequest,
  ReviewAction,
  SectionFeedback,
  DigestReviewRequest,
  ReviseDigestSectionRequest,
  DigestFilters,
  DigestGenerationProgress,
} from "./digest"

// Podcast types
export type {
  ScriptLength,
  ScriptStatus,
  AudioStatus,
  Speaker,
  DialogueEmphasis,
  SectionType,
  DialogueTurn,
  PodcastSection,
  ScriptSource,
  PodcastScript,
  PodcastScriptRecord,
  ScriptRevisionEntry,
  ScriptListItem,
  Podcast,
  PodcastListItem,
  PodcastDetail,
  PodcastStatistics,
  ApprovedScript,
  GenerateScriptRequest,
  GenerateScriptResponse,
  ScriptReviewAction,
  ScriptReviewRequest,
  ReviseScriptSectionRequest,
  GenerateAudioRequest,
  AudioGenerationProgress,
  ScriptReviewStatistics,
} from "./podcast"

// Chat types
export type {
  ArtifactType,
  MessageRole,
  MessageMetadata,
  ChatMessage,
  Conversation,
  ConversationListItem,
  CreateConversationRequest,
  SendMessageRequest,
  MessageChunk,
  SuggestedAction,
  ChatConfig,
} from "./chat"

// Prompt types
export type {
  PromptInfo,
  PromptListResponse,
  PromptUpdateRequest,
  PromptUpdateResponse,
  PromptTestRequest,
  PromptTestResponse,
} from "./prompt"

// Audio Digest types
export type {
  AudioDigestStatus,
  AudioDigestProvider,
  AudioDigestVoice,
  AudioDigestListItem,
  AudioDigestDetail,
  AudioDigestStatistics,
  CreateAudioDigestRequest,
  CreateAudioDigestResponse,
  AudioDigestFilters,
  AvailableDigest,
  VoiceOption,
  ProviderOption,
} from "./audio-digest"

// Job History types (Task Audit Log)
export type { JobHistoryItem, JobHistoryResponse, JobHistoryFilters } from "./job-history"

// Content Query types
export type { ContentQuery, ContentQueryPreview } from "./query"

// Notification types
export type {
  NotificationEventType,
  NotificationEvent,
  NotificationEventListResponse,
  UnreadCountResponse,
  DeviceRegistration,
  NotificationPreference,
  NotificationPreferencesResponse,
} from "./notification"

/**
 * Common API response wrapper
 *
 * Standard response format for paginated lists.
 * Field names use snake_case to match the Python backend.
 */
export interface PaginatedResponse<T> {
  /** Data items */
  items: T[]
  /** Total count (without pagination) */
  total: number
  /** Current page offset */
  offset: number
  /** Page size limit */
  limit: number
  /** Whether there are more items */
  has_more: boolean
}

/**
 * API error response
 */
export interface ApiError {
  /** Error message */
  message: string
  /** Error code */
  code: string
  /** Additional details */
  details?: Record<string, unknown>
}

/**
 * Generic task response for async operations
 */
export interface TaskResponse {
  /** Task ID for tracking */
  taskId: string
  /** Task status */
  status: "queued" | "processing" | "completed" | "failed"
  /** Status message */
  message: string
}

/**
 * Sort order for table sorting
 */
export type SortOrder = "asc" | "desc"
