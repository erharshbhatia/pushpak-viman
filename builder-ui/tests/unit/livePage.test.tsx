// @vitest-environment jsdom
/**
 * The Live page's sections (pages/live): the live workflows with how customers start each and
 * the two chats, the not-live line, the main menu, and the routing for developers. The model is
 * covered by live.test.ts; the real engine by tests/e2e/chat.spec.ts and leftovers.spec.ts.
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, describe, expect, it } from "vitest"

import type { IntentRoute, LiveModel, RootRow } from "@/pages/live/model/derive"
import { LiveTable } from "@/pages/live/ui/LiveTable"
import { MenuCard } from "@/pages/live/ui/MenuCard"
import { RoutingTable } from "@/pages/live/ui/RoutingTable"

afterEach(() => {
  cleanup()
})

const RESTART: RootRow = {
  graphId: "restart_instance",
  title: "Restart an instance",
  active: 1,
  shownVersion: 1,
  intents: [
    {
      id: "RESTART_INSTANCE",
      description: "Customer wants an instance restarted",
      buttons: ["menu.restart"],
      menuLabel: "",
      examples: 10,
    },
  ],
  channels: ["WEB", "WHATSAPP"],
  status: "offered",
  clash: null,
}

const DRAFT_ONLY: RootRow = {
  ...RESTART,
  graphId: "gpu_faq",
  title: "GPU-basics questions",
  active: null,
  shownVersion: null,
  intents: [],
  status: "no-active-version",
}

const ROUTE: IntentRoute = {
  intent: "RESTART_INSTANCE",
  description: "Customer wants an instance restarted",
  graphId: "restart_instance",
  version: 1,
  title: "Restart an instance",
  buttons: ["menu.restart"],
  label: "Restart an instance",
  channels: ["WHATSAPP"],
  eligible: false,
}

const MODEL: LiveModel = {
  roots: [RESTART, DRAFT_ONLY],
  routes: [ROUTE],
  menu: { mode: "buttons", entries: [ROUTE] },
  subgraphs: [],
  complete: true,
  channels: ["WEB", "WHATSAPP"],
}

function renderIn(node: React.ReactNode) {
  render(<MemoryRouter>{node}</MemoryRouter>)
}

describe("Live page", () => {
  it("lists each live workflow with how customers start it, where, and both chats", () => {
    renderIn(<LiveTable live={[RESTART]} notLive={[DRAFT_ONLY]} />)
    const row = screen.getByTestId("live-root-restart_instance")

    expect(row.textContent).toContain("Live · version 1")
    expect(row.textContent).toContain(
      "saying they want “Customer wants an instance restarted”10 example phrases · or from the main menu",
    )
    expect(row.textContent).toContain("Website chat, WhatsApp")
    expect(within(row).getByRole("link", { name: "Test chat" }).getAttribute("href")).toBe(
      "/chat?target=version&graph=restart_instance&version=1&go=1",
    )
    expect(
      within(row).getByRole("link", { name: "As a customer today" }).getAttribute("href"),
    ).toBe("/chat?target=orchestrator")
    expect(screen.getByTestId("live-not-live").textContent).toBe(
      "Not live: 1 workflowGPU-basics questions. Open one and press “Go live” to offer it.",
    )
  })

  it("says when nothing is live", () => {
    renderIn(<LiveTable live={[]} notLive={[]} />)

    expect(screen.getByTestId("live-roots").textContent).toContain("Nothing is live yet.")
    expect(screen.queryByTestId("live-not-live")).toBeNull()
  })

  it("shows the main menu and the routing on the channel", () => {
    renderIn(
      <>
        <MenuCard model={MODEL} channel="WEB" />
        <RoutingTable model={MODEL} channel="WEB" />
      </>,
    )

    expect(screen.getByRole("heading", { name: "The main menu on Website chat" })).toBeTruthy()
    expect(screen.getByTestId("live-menu").textContent).toBe(
      "1Restart an instanceCustomer wants an instance restarted (version 1)",
    )
    const route = screen.getByTestId("live-route-RESTART_INSTANCE")

    expect(route.textContent).toContain("restart_instance@1")
    expect(route.textContent).toContain("no (only WhatsApp)")
    expect(within(route).getByRole("link").getAttribute("href")).toBe(
      "/graphs/restart_instance/v/1",
    )
  })
})
