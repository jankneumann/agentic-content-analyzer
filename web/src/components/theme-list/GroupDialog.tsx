import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { themeListApi, type ThemeList } from "@/lib/api/theme-list"
import { NativeSelect } from "./NativeSelect"

/** An area has no `areaId`. Without an `id` it is new. */
export interface GroupTarget {
  id?: number
  name: string
  areaId?: number
  /** Nothing in it, so it can be deleted. */
  isEmpty?: boolean
}

interface GroupDialogProps {
  list: ThemeList
  target: GroupTarget
  busy: boolean
  run: (action: () => Promise<unknown>, done: string) => void
  onClose: () => void
}

export function GroupDialog({ list, target, busy, run, onClose }: GroupDialogProps) {
  const [name, setName] = useState(target.name)
  const [areaId, setAreaId] = useState(String(target.areaId ?? ""))
  const kind = target.areaId === undefined ? "area" : "group"
  const title = kind === "area" ? "Area" : "Group"
  const { id } = target
  const changed = name.trim() !== target.name || areaId !== String(target.areaId ?? "")

  const save = () => {
    const area = areaId ? Number(areaId) : undefined
    if (id === undefined) run(() => themeListApi.createGroup(name.trim(), area), `${title} added`)
    else run(() => themeListApi.updateGroup(id, { name: name.trim(), area_id: area }), `${title} saved`)
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{id === undefined ? `New ${kind}` : target.name}</DialogTitle>
          <DialogDescription>
            {kind === "area" ? "An area holds groups." : "A group holds themes."}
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
            <Label htmlFor="group-name">Name</Label>
            <Input id="group-name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          {kind === "group" && (
            <div className="space-y-2">
              <Label htmlFor="group-area">Area</Label>
              <NativeSelect
                id="group-area"
                value={areaId}
                onChange={setAreaId}
                groups={[{ label: "Areas", options: list.areas.map((a) => ({ value: String(a.id), label: a.name })) }]}
              />
            </div>
          )}
          <DialogFooter>
            {id !== undefined && (
              <Button
                type="button"
                variant="outline"
                className="sm:mr-auto"
                disabled={busy || !target.isEmpty}
                title={target.isEmpty ? undefined : "Move or remove what is in it first"}
                onClick={() => run(() => themeListApi.deleteGroup(id), `${title} deleted`)}
              >
                Delete
              </Button>
            )}
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy || !name.trim() || !changed}>Save</Button>
          </DialogFooter>
          {id !== undefined && !target.isEmpty && (
            <p className="text-muted-foreground text-sm">
              Only an empty {kind} can be deleted.
            </p>
          )}
        </form>
      </DialogContent>
    </Dialog>
  )
}
