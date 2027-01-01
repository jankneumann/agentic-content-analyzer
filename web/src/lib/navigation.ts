/**
 * Navigation Configuration
 *
 * Defines the sidebar navigation structure for the application.
 * Each item maps to a route and includes metadata for display.
 *
 * The navigation is organized into groups:
 * - Pipeline: Main workflow steps (newsletters → podcasts)
 * - Management: Review and approval workflows
 * - System: Settings and configuration
 */

import {
  Library,
  Download,
  Sparkles,
  BarChart3,
  FileText,
  Mic,
  Radio,
  Headphones,
  LayoutDashboard,
  Settings,
  CheckSquare,
  ClipboardList,
  Link2,
  ListChecks,
  ListTree,
  Newspaper,
  Rss,
  Tags,
  Activity,
  type LucideIcon,
} from "lucide-react"

/**
 * Navigation item definition
 */
export interface NavItem {
  /** Display title */
  title: string
  /** Route path */
  href: string
  /** Lucide icon component */
  icon: LucideIcon
  /** Optional description for tooltips */
  description?: string
  /** Badge content (e.g., count of pending items) */
  badge?: string | number
  /** Whether this item is disabled */
  disabled?: boolean
}

/**
 * Navigation group (section in sidebar)
 */
export interface NavGroup {
  /** Group title (displayed as section header) */
  title: string
  /** Items in this group */
  items: NavItem[]
}

/**
 * Main navigation configuration
 *
 * Organized by functional area to help users understand
 * the workflow and find what they need quickly.
 */
export const navigation: NavGroup[] = [
  {
    title: "Overview",
    items: [
      {
        title: "Dashboard",
        href: "/",
        icon: LayoutDashboard,
        description: "Overview and recent activity",
      },
    ],
  },
  {
    title: "Pipeline",
    items: [
      {
        title: "Ingest",
        href: "/ingest",
        icon: Download,
        description: "Configure and trigger content ingestion",
      },
      {
        title: "Content",
        href: "/contents",
        icon: Library,
        description: "Unified content from all sources",
      },
      {
        title: "Summaries",
        href: "/summaries",
        icon: Sparkles,
        description: "AI-generated newsletter summaries",
      },
      {
        title: "Themes",
        href: "/themes",
        icon: BarChart3,
        description: "How often, when and where your themes come up",
      },
      {
        title: "Digests",
        href: "/digests",
        icon: FileText,
        description: "Daily and weekly digest documents",
      },
      {
        title: "Scripts",
        href: "/scripts",
        icon: Mic,
        description: "Podcast dialogue scripts",
      },
      {
        title: "Podcasts",
        href: "/podcasts",
        icon: Radio,
        description: "Generated audio podcasts",
      },
      {
        title: "Audio Digests",
        href: "/audio-digests",
        icon: Headphones,
        description: "Single-voice TTS audio from digests",
      },
    ],
  },
  {
    title: "Management",
    items: [
      {
        title: "Review Queue",
        href: "/review",
        icon: CheckSquare,
        description: "Items pending review and approval",
      },
      {
        title: "Theme List",
        href: "/theme-list",
        icon: ListTree,
        description: "Areas, groups and themes articles are filed under",
      },
      {
        title: "Theme Matches",
        href: "/theme-matches",
        icon: Tags,
        description: "The themes of your new articles",
      },
      {
        title: "Publications",
        href: "/publications",
        icon: Rss,
        description: "Which newsletters and feeds to keep or reject",
      },
      {
        title: "Article Types",
        href: "/article-types",
        icon: Newspaper,
        description: "Which newsletters are single articles or news collections",
      },
      {
        title: "Theme Questions",
        href: "/theme-questions",
        icon: ListChecks,
        description: "Your answers for choosing the theme matching model",
      },
      {
        title: "Link Questions",
        href: "/link-questions",
        icon: Link2,
        description: "Your answers on whether models can find links between articles",
      },
      {
        title: "Task History",
        href: "/task-history",
        icon: ClipboardList,
        description: "Historical job execution audit log",
      },
    ],
  },
  {
    title: "System",
    items: [
      {
        title: "Settings",
        href: "/settings",
        icon: Settings,
        description: "Application configuration",
      },
      {
        title: "Status",
        href: "/status",
        icon: Activity,
        description: "System health and connections",
      },
    ],
  },
]

/**
 * Get a flat list of all navigation items
 *
 * Useful for route matching and breadcrumb generation.
 */
export function getAllNavItems(): NavItem[] {
  return navigation.flatMap((group) => group.items)
}

/**
 * Find navigation item by path
 *
 * @param path - Route path to find
 * @returns NavItem if found, undefined otherwise
 */
export function findNavItemByPath(path: string): NavItem | undefined {
  return getAllNavItems().find((item) => item.href === path)
}

/**
 * Get breadcrumb trail for a given path
 *
 * @param path - Current route path
 * @returns Array of breadcrumb items (always includes Dashboard)
 */
export function getBreadcrumbs(
  path: string
): Array<{ title: string; href: string }> {
  const breadcrumbs: Array<{ title: string; href: string }> = []

  // Always start with Dashboard unless we're already there
  if (path !== "/") {
    breadcrumbs.push({ title: "Dashboard", href: "/" })
  }

  // Find the current page
  const currentItem = findNavItemByPath(path)
  if (currentItem) {
    breadcrumbs.push({ title: currentItem.title, href: currentItem.href })
    return breadcrumbs
  }

  // One item of a list page, such as /summaries/160
  const [, listPath, id] = path.match(/^(\/[^/]+)\/(\d+)$/) ?? []
  const listItem = listPath && findNavItemByPath(listPath)
  if (listItem) {
    breadcrumbs.push({ title: listItem.title, href: listItem.href })
    breadcrumbs.push({ title: id, href: path })
  }

  return breadcrumbs
}
