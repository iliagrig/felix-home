import { type ReactNode, useEffect, useId } from "react"

/** A modal over the page; Escape does what `onClose` does. */
export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: ReactNode
}) {
  const heading = useId()
  useEffect(() => {
    const onEscape = (event: KeyboardEvent) => event.key === "Escape" && onClose()
    addEventListener("keydown", onEscape)
    return () => removeEventListener("keydown", onEscape)
  }, [onClose])
  return (
    <div className="backdrop">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby={heading}>
        <h2 id={heading}>{title}</h2>
        {children}
      </div>
    </div>
  )
}

/** A plugin's link, if it is the web's: a step's text is the plugin's, so no `javascript:`. */
export function webLink(link: string | null): string | null {
  if (!link) return null
  try {
    return ["http:", "https:"].includes(new URL(link).protocol) ? link : null
  } catch {
    return null
  }
}
