/**
 * Large dialog for reading
 *
 * Fills nearly the whole window. The heading stays in place while the
 * content scrolls, and an optional link opens the same view as its own page.
 */

import type { ReactNode } from "react"

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

interface ReadingDialogProps {
  open: boolean
  onClose: () => void
  title: ReactNode
  description: ReactNode
  /** Link to the same view as its own page */
  pageLink?: ReactNode
  footer?: ReactNode
  children: ReactNode
}

export function ReadingDialog({
  open,
  onClose,
  title,
  description,
  pageLink,
  footer,
  children,
}: ReadingDialogProps) {
  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="flex h-[95dvh] w-[95vw] max-w-[95vw] flex-col overflow-hidden p-4 sm:p-6">
        <DialogHeader className="shrink-0 pr-8 text-left">
          <DialogTitle className="leading-snug">{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
          {pageLink}
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer && (
          <DialogFooter className="shrink-0">{footer}</DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  )
}
