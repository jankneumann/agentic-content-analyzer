import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { themeListApi, type ListedTheme, type ThemeList } from "@/lib/api/theme-list"
import { changedFields, toThemeForm } from "@/lib/theme-list"
import { NativeSelect } from "./NativeSelect"

interface ThemeDialogProps {
  list: ThemeList
  /** Left out for a new theme. */
  theme?: ListedTheme
  /** Group a new theme starts in. */
  groupId?: number
  busy: boolean
  run: (action: () => Promise<unknown>, done: string) => void
  onClose: () => void
}

export function ThemeDialog({ list, theme, groupId, busy, run, onClose }: ThemeDialogProps) {
  const [before] = useState(() => toThemeForm(theme, groupId))
  const [form, setForm] = useState(before)
  const [mergeInto, setMergeInto] = useState("")
  const [confirmRemove, setConfirmRemove] = useState(false)
  const set = (change: Partial<typeof form>) => setForm({ ...form, ...change })

  const change = changedFields(before, form)
  const changed = Object.keys(change).length > 0
  const groups = list.areas.map((area) => ({
    label: area.name,
    options: area.groups.map((group) => ({ value: String(group.id), label: group.name })),
  }))
  const others = [
    ...list.areas.flatMap((area) => area.groups),
    { name: "Not grouped yet", themes: list.ungrouped },
  ].map((group) => ({
    label: group.name,
    options: group.themes
      .filter((other) => other.slug !== theme?.slug)
      .map((other) => ({ value: other.slug, label: other.name })),
  }))
  const target = others.flatMap((group) => group.options).find((o) => o.value === mergeInto)

  const save = () =>
    theme
      ? run(() => themeListApi.updateTheme(theme.slug, change), "Theme saved")
      : run(
          () =>
            themeListApi.createTheme({
              ...change,
              name: form.name.trim(),
              group_id: form.groupId ? Number(form.groupId) : null,
            }),
          "Theme added"
        )

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{theme ? theme.name : "New theme"}</DialogTitle>
          <DialogDescription>
            The definition decides which articles belong to the theme.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            save()
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="theme-name">Name</Label>
            <Input id="theme-name" required maxLength={200} value={form.name} onChange={(e) => set({ name: e.target.value })} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="theme-definition">Definition</Label>
            <Textarea id="theme-definition" rows={3} maxLength={2000} value={form.definition} onChange={(e) => set({ definition: e.target.value })} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="theme-group">Group</Label>
            <NativeSelect id="theme-group" value={form.groupId} onChange={(value) => set({ groupId: value })} empty="Not grouped yet" groups={groups} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="theme-names">Other names, one per line</Label>
            <Textarea id="theme-names" rows={4} className="max-h-48" value={form.otherNames} onChange={(e) => set({ otherNames: e.target.value })} />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy || !form.name.trim() || (!!theme && !changed)}>
              {theme ? "Save" : "Add theme"}
            </Button>
          </DialogFooter>
        </form>
        {theme && (
          <div className="space-y-4 border-t pt-4">
            <div className="space-y-2">
              <Label htmlFor="theme-merge">Same subject as another theme?</Label>
              <div className="flex flex-col gap-2 sm:flex-row">
                <NativeSelect id="theme-merge" value={mergeInto} onChange={setMergeInto} empty="Choose a theme" groups={others} />
                <Button
                  variant="outline"
                  disabled={busy || !target}
                  onClick={() => run(() => themeListApi.mergeTheme(theme.slug, mergeInto), `Merged into ${target?.label}`)}
                >
                  Merge
                </Button>
              </div>
              {target && (
                <p className="text-muted-foreground text-sm">
                  &ldquo;{theme.name}&rdquo; and its other names will lead to &ldquo;{target.label}&rdquo;. This can&rsquo;t be undone.
                </p>
              )}
            </div>
            <Button
              variant={confirmRemove ? "destructive" : "outline"}
              disabled={busy}
              onClick={() =>
                confirmRemove
                  ? run(() => themeListApi.retireTheme(theme.slug), "Theme removed")
                  : setConfirmRemove(true)
              }
            >
              {confirmRemove ? "Yes, remove it from the list" : "Remove from list"}
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
