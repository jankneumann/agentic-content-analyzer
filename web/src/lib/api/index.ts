/**
 * API Module Exports
 *
 * Central export point for all API-related functionality.
 */

// Core client
export { apiClient, ApiClientError, isApiError } from "./client"

// Query keys for TanStack Query
export { queryKeys } from "./query-keys"

// Workflows
export * from "./workflows"

// Auth
export { checkSession, login, logout, isAuthEnabled } from "./auth"

// Entity-specific API functions
export * from "./summaries"
export * from "./scripts"
export * from "./digests"
export * from "./podcasts"
export * from "./chat"
export * from "./prompts"
export * from "./settings"
