import { Outlet } from "react-router-dom"

import { HelpDrawerProvider } from "@/features/help"

import { ConsoleShell } from "./ConsoleShell"

/** The frame every page sits in: the sidebar and the guide's drawer. Each page lays out its own area. */
export function ShellRoute() {
  return (
    <HelpDrawerProvider>
      <ConsoleShell>
        <Outlet />
      </ConsoleShell>
    </HelpDrawerProvider>
  )
}
