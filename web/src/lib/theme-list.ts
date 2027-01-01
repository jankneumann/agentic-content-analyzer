import type { ListedTheme, ThemeChange, ThemeList } from "@/lib/api/theme-list"

/** The parts of the list that contain the text: theme names, other names and definitions. */
export function filterThemeList(list: ThemeList, text: string): ThemeList {
  const wanted = text.trim().toLowerCase()
  if (!wanted) return list
  const fits = (theme: ListedTheme) =>
    [theme.name, theme.definition ?? "", ...theme.other_names].some((value) =>
      value.toLowerCase().includes(wanted)
    )
  return {
    ...list,
    ungrouped: list.ungrouped.filter(fits),
    areas: list.areas
      .map((area) => ({
        ...area,
        groups: area.groups
          .map((group) => ({ ...group, themes: group.themes.filter(fits) }))
          .filter((group) => group.themes.length > 0),
      }))
      .filter((area) => area.groups.length > 0),
  }
}

export interface ThemeOption {
  value: string
  label: string
  otherNames: string[]
  definition: string
}

export type ThemeOptions = { label: string; options: ThemeOption[] }[]

/** The approved themes by group, to choose from. */
export function themeOptions(list: ThemeList): ThemeOptions {
  const ungrouped = { name: "Not grouped yet", themes: list.ungrouped }
  return [...list.areas.flatMap((area) => area.groups), ungrouped].map((group) => ({
    label: group.name,
    options: group.themes
      .filter((theme) => theme.status !== "proposed")
      .map((theme) => ({
        value: theme.slug,
        label: theme.name,
        otherNames: theme.other_names,
        definition: theme.definition ?? "",
      })),
  }))
}

interface FoundTheme extends ThemeOption {
  /** Why it was found, or its group */
  hint?: string
}

const wordsOf = (text: string) => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []

/**
 * The themes that contain all typed words, the closest first: by name, by another
 * name, then by any part of either or the definition. Without a text, all by group.
 */
export function findThemes(
  groups: ThemeOptions,
  text: string
): { label: string; options: FoundTheme[] }[] {
  const typed = wordsOf(text)
  if (typed.length === 0) return groups.filter((group) => group.options.length > 0)

  // The reader may have typed only the start of a word
  const named = (name: string) =>
    typed.every((part) => wordsOf(name).some((word) => word.startsWith(part)))
  const byName: FoundTheme[] = []
  const byOtherName: FoundTheme[] = []
  const byContent: FoundTheme[] = []
  for (const group of groups) {
    for (const option of group.options) {
      const otherName = option.otherNames.find(named)
      const all = [option.label, ...option.otherNames, option.definition].join(" ").toLowerCase()
      if (named(option.label)) byName.push({ ...option, hint: group.label })
      else if (otherName) byOtherName.push({ ...option, hint: `Also called ${otherName}` })
      else if (typed.every((part) => all.includes(part)))
        byContent.push({ ...option, hint: option.definition || group.label })
    }
  }
  const found = [...byName, ...byOtherName, ...byContent]
  return found.length > 0 ? [{ label: "", options: found }] : []
}

export interface ThemeForm {
  name: string
  definition: string
  groupId: string
  otherNames: string
}

export const toThemeForm = (theme?: ListedTheme, groupId?: number): ThemeForm => ({
  name: theme?.name ?? "",
  definition: theme?.definition ?? "",
  groupId: String(theme?.group_id ?? groupId ?? ""),
  otherNames: (theme?.other_names ?? []).join("\n"),
})

/** Only the fields that differ, so an older tab doesn't undo other changes. */
export function changedFields(before: ThemeForm, after: ThemeForm): ThemeChange {
  const change: ThemeChange = {}
  if (after.name.trim() !== before.name) change.name = after.name.trim()
  if (after.definition.trim() !== before.definition)
    change.definition = after.definition.trim() || null
  if (after.groupId !== before.groupId)
    change.group_id = after.groupId ? Number(after.groupId) : null
  if (after.otherNames !== before.otherNames)
    change.other_names = after.otherNames
      .split("\n")
      .map((name) => name.trim())
      .filter(Boolean)
  return change
}
