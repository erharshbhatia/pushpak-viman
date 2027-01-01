import { useEffect } from "react"

/** The class on <html> that turns on the console's look (app/styles/console.css). */
export const CONSOLE_SCOPE_CLASS = "console-scope"

/**
 * Turns on the console's fonts and reset while the calling screen is mounted. It sits on
 * <html> rather than a wrapper so popups that Base UI renders into <body> get it too, and it
 * is removed again on unmount so builder pages keep their own look.
 */
export function useConsoleScope(): void {
  useEffect(() => {
    const root = document.documentElement

    root.classList.add(CONSOLE_SCOPE_CLASS)

    return () => root.classList.remove(CONSOLE_SCOPE_CLASS)
  }, [])
}
