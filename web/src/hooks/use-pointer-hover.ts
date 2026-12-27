/**
 * Pointer Detection Hooks
 *
 * A mouse can hover over a link and handles several browser tabs well;
 * a finger can do neither. Links use this to decide how they behave.
 */

import { useSyncExternalStore } from "react"

import { isNative, isTauri } from "@/lib/platform"

const HOVER_QUERY = "(hover: hover) and (pointer: fine)"

function subscribe(onChange: () => void) {
  const query = window.matchMedia?.(HOVER_QUERY)
  query?.addEventListener("change", onChange)
  return () => query?.removeEventListener("change", onChange)
}

/** Whether the main pointer can hover, as a mouse can */
export function usePointerHover(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia?.(HOVER_QUERY).matches ?? false
  )
}

/**
 * Link attributes that open a new browser tab on a computer
 *
 * Phones and the installed apps have no useful browser tabs, so links
 * open in place there.
 */
export function useNewTabProps(): { target?: "_blank"; rel?: string } {
  const canHover = usePointerHover()
  return canHover && !isNative() && !isTauri()
    ? { target: "_blank", rel: "noopener" }
    : {}
}
