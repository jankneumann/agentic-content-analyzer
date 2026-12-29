import { useId } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { Checkbox } from "@/components/ui/checkbox"
import { publicationsApi, type MailLabel } from "@/lib/api/publications"
import { themeListApi } from "@/lib/api/theme-list"

const KEY = ["mail-labels"]

/** Which Gmail labels are imported, and what each says about its emails. */
export function MailLabels() {
  const queryClient = useQueryClient()
  const labels = useQuery({ queryKey: KEY, queryFn: publicationsApi.readLabels })
  const themes = useQuery({ queryKey: ["theme-list"], queryFn: themeListApi.read })
  const save = useMutation({
    mutationFn: publicationsApi.setLabel,
    // One after another, so the last click is the one that stays.
    scope: { id: "mail-labels" },
    onMutate: async (changed) => {
      await queryClient.cancelQueries({ queryKey: KEY })
      queryClient.setQueryData<MailLabel[]>(KEY, (old) =>
        old?.map((row) => (row.label === changed.label ? changed : row))
      )
    },
    onError: (failure) => toast.error(`The label was not saved: ${failure.message}`),
    // Which articles are left out can change with it
    onSettled: () => queryClient.invalidateQueries(),
  })

  if (labels.error) return <p>The mail labels could not be loaded: {labels.error.message}</p>
  if (!labels.data?.length) return null
  const areas = (themes.data?.areas ?? []).map((area) => area.name)

  return (
    <details className="space-y-3">
      <summary className="cursor-pointer text-xl font-semibold">
        Mail labels ({labels.data.length})
      </summary>
      <p>
        Your Gmail labels are a hint. Themes from the areas you choose are always considered, and
        the text decides which ones fit.
      </p>
      <ul className="divide-y border-y">
        {labels.data.map((row) => (
          <LabelRow key={row.label} row={row} areas={areas} onChange={save.mutate} />
        ))}
      </ul>
    </details>
  )
}

interface LabelRowProps {
  row: MailLabel
  areas: string[]
  onChange: (row: MailLabel) => void
}

function LabelRow({ row, areas, onChange }: LabelRowProps) {
  // An area that was renamed or deleted stays visible, so that it can be taken off
  const missing = row.areas.filter((area) => !areas.includes(area))
  const toggleArea = (area: string, on: boolean) =>
    onChange({ ...row, areas: on ? [...row.areas, area] : row.areas.filter((a) => a !== area) })

  return (
    <li className="space-y-3 py-4">
      <h3 className="font-medium">{row.name}</h3>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Option
          label="Import"
          checked={row.enabled}
          onChange={(enabled) => onChange({ ...row, enabled })}
        />
        <Option
          label="Keep only articles that fit your themes"
          checked={row.only_fitting}
          onChange={(only_fitting) => onChange({ ...row, only_fitting })}
        />
      </div>
      {row.article_type === "aggregator" && (
        <p className="text-muted-foreground text-sm">Every email is treated as a collection.</p>
      )}
      <fieldset className="space-y-2">
        <legend className="text-muted-foreground text-sm">Theme areas</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {[...areas, ...missing].map((area) => (
            <Option
              key={area}
              label={missing.includes(area) ? `${area} (not on your theme list)` : area}
              checked={row.areas.includes(area)}
              onChange={(on) => toggleArea(area, on)}
            />
          ))}
        </div>
      </fieldset>
    </li>
  )
}

interface OptionProps {
  label: string
  checked: boolean
  onChange: (checked: boolean) => void
}

function Option({ label, checked, onChange }: OptionProps) {
  const id = useId()
  return (
    <div className="flex items-center gap-2">
      <Checkbox id={id} checked={checked} onCheckedChange={(value) => onChange(value === true)} />
      <label htmlFor={id} className="cursor-pointer py-1 text-sm">{label}</label>
    </div>
  )
}
