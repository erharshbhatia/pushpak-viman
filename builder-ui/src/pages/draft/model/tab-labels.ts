import type { DraftTab } from "@/shared/config/routes"

/** The draft editor's tab names, as the header shows them. */
export const DRAFT_TAB_LABELS: Record<DraftTab, string> = {
  canvas: "Canvas",
  settings: "Settings",
  scenarios: "Tests",
  publish: "Go live",
}
