/** The managed theme list: areas, groups and themes. */

import { apiClient } from "./client"

const BASE = "/kb/theme-list"

export interface ListedTheme {
  slug: string
  name: string
  definition: string | null
  status: string
  group_id: number | null
  other_names: string[]
  mention_count: number
}

export interface ThemeGroup {
  id: number
  name: string
  themes: ListedTheme[]
}

export interface ThemeArea {
  id: number
  name: string
  groups: ThemeGroup[]
}

export interface ThemeList {
  areas: ThemeArea[]
  ungrouped: ListedTheme[]
  proposed_count: number
}

/** Fields that are left out stay unchanged. */
export interface ThemeChange {
  name?: string
  definition?: string | null
  group_id?: number | null
  other_names?: string[]
}

export const themeListApi = {
  read: () => apiClient.get<ThemeList>(BASE),
  approve: () => apiClient.post<{ approved: number }>(`${BASE}/approve`),
  createTheme: (theme: ThemeChange & { name: string }) => apiClient.post(`${BASE}/themes`, theme),
  updateTheme: (slug: string, change: ThemeChange) =>
    apiClient.patch(`${BASE}/themes/${slug}`, change),
  mergeTheme: (slug: string, into: string) =>
    apiClient.post(`${BASE}/themes/${slug}/merge`, { into }),
  retireTheme: (slug: string) => apiClient.delete(`${BASE}/themes/${slug}`),
  /** Without an area this creates an area. */
  createGroup: (name: string, areaId?: number) =>
    apiClient.post(`${BASE}/groups`, { name, area_id: areaId }),
  updateGroup: (id: number, change: { name?: string; area_id?: number }) =>
    apiClient.patch(`${BASE}/groups/${id}`, change),
  deleteGroup: (id: number) => apiClient.delete(`${BASE}/groups/${id}`),
}
