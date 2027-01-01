/**
 * The usual console page area, in its own module: routes import it without pulling the whole
 * console shell (sidebar, menus, toasts) into the first-load bundle.
 */
import type { ReactNode } from "react"

/** The usual page area: 28px / 40px padding, header and content 24px apart. */
export function ConsoleContent({ children }: { children: ReactNode }) {
  return <div className="flex flex-1 flex-col gap-6 px-5 py-7 md:px-10">{children}</div>
}
