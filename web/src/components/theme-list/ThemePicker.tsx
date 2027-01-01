import { useId, useRef, useState, type KeyboardEvent } from "react"

import { Input } from "@/components/ui/input"
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import { findThemes, type ThemeOptions } from "@/lib/theme-list"
import { cn } from "@/lib/utils"

interface ThemePickerProps {
  /** Says what the theme is for, to screen readers */
  label: string
  placeholder: string
  /** Address of the chosen theme. Without one the field is empty again after a choice. */
  value?: string | null
  onPick: (theme: string) => void
  themes: ThemeOptions
}

/** A field that finds themes while typing. Empty, it offers all of them by group. */
export function ThemePicker({ label, placeholder, value, onPick, themes }: ThemePickerProps) {
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  // Null while the reader isn't typing
  const [text, setText] = useState<string | null>(null)
  const [active, setActive] = useState(-1)

  const groups = findThemes(themes, text ?? "")
  const found = groups.flatMap((group) => group.options)
  const chosen = themes.flatMap((group) => group.options).find((option) => option.value === value)
  const optionId = (theme: string) => `${id}-${theme}`

  const close = () => {
    setOpen(false)
    setText(null)
    setActive(-1)
  }
  const pick = (theme: string) => {
    close()
    onPick(theme)
  }
  const type = (typed: string) => {
    setText(typed)
    setOpen(true)
    setActive(typed.trim() ? 0 : -1)
    list.current?.scrollTo(0, 0)
  }
  const handleKey = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) return // The key belongs to the input method
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      if (!open) return setOpen(true)
      if (found.length === 0) return
      const step = event.key === "ArrowDown" ? 1 : -1
      const next = active < 0 && step < 0 ? found.length - 1 : (active + step + found.length) % found.length
      setActive(next)
      document.getElementById(optionId(found[next].value))?.scrollIntoView({ block: "nearest" })
    } else if (event.key === "Enter" && open) {
      event.preventDefault()
      if (found[active]) pick(found[active].value)
    }
  }

  return (
    <Popover open={open} onOpenChange={(next) => !next && close()}>
      <PopoverAnchor asChild>
        <Input
          ref={input}
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          aria-controls={`${id}-list`}
          aria-autocomplete="list"
          aria-activedescendant={open && found[active] ? optionId(found[active].value) : undefined}
          autoComplete="off"
          placeholder={placeholder}
          value={text ?? chosen?.label ?? ""}
          onChange={(event) => type(event.target.value)}
          onFocus={(event) => event.target.select()}
          onClick={() => setOpen(true)}
          onKeyDown={handleKey}
        />
      </PopoverAnchor>
      <PopoverContent
        ref={list}
        role="presentation"
        align="start"
        className="max-h-[min(20rem,var(--radix-popover-content-available-height))] w-(--radix-popover-trigger-width) min-w-64 overflow-y-auto p-1"
        // The reader keeps typing in the field
        onOpenAutoFocus={(event) => event.preventDefault()}
        onCloseAutoFocus={(event) => event.preventDefault()}
        onInteractOutside={(event) => {
          if (input.current?.contains(event.target as Node)) event.preventDefault()
        }}
        onMouseDown={(event) => event.preventDefault()}
      >
        <div id={`${id}-list`} role="listbox" aria-label={label}>
          {groups.map((group, index) => (
            <div key={index} role="group" aria-label={group.label || undefined}>
              {group.label && (
                <p className="text-muted-foreground px-2 pt-2 pb-1 text-xs font-medium">{group.label}</p>
              )}
              {group.options.map((option) => (
                <div
                  key={option.value}
                  id={optionId(option.value)}
                  role="option"
                  aria-selected={option === found[active]}
                  className={cn(
                    "hover:bg-accent cursor-pointer rounded-sm px-2 py-2 text-sm",
                    option === found[active] && "bg-accent"
                  )}
                  onClick={() => pick(option.value)}
                >
                  <p className="break-words">{option.label}</p>
                  {option.hint && (
                    <p className="text-muted-foreground line-clamp-2 text-xs">{option.hint}</p>
                  )}
                </div>
              ))}
            </div>
          ))}
        </div>
        {found.length === 0 && (
          <p role="status" className="px-2 py-2 text-sm">No other theme found</p>
        )}
      </PopoverContent>
    </Popover>
  )
}
