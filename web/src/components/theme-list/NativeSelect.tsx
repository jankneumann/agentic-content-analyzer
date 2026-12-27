interface NativeSelectProps {
  id: string
  /** For a select without a visible label */
  label?: string
  value: string
  onChange: (value: string) => void
  /** Text of the choice without a value. Left out when a value is needed. */
  empty?: string
  groups: { label: string; options: { value: string; label: string }[] }[]
}

/** The browser's own select: phones show their picker, which suits long lists. */
export function NativeSelect({ id, label, value, onChange, empty, groups }: NativeSelectProps) {
  return (
    <select
      id={id}
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className="border-input bg-background focus-visible:ring-ring h-9 w-full min-w-0 rounded-md border px-3 text-base focus-visible:ring-2 focus-visible:outline-none md:text-sm"
    >
      {empty !== undefined && <option value="">{empty}</option>}
      {groups
        .filter((group) => group.options.length > 0)
        .map((group, index) => (
          <optgroup key={index} label={group.label}>
            {group.options.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </optgroup>
        ))}
    </select>
  )
}
