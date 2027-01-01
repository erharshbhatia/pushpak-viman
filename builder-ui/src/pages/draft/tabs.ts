/**
 * The draft editor's tabs, each loaded on first open. A second entry point beside index.ts:
 * the router imports these wrappers up front, and index.ts would pull the whole draft page
 * into the first load with them, so each tab keeps its own chunk this way.
 */
import { lazy } from "react"

/** The Canvas tab (`/graphs/:graphId/draft`). */
export const CanvasTab = lazy(() => import("./ui/CanvasTab"))
export const SettingsTab = lazy(() => import("./ui/SettingsTab"))
/** The Tests tab (`scenarios` in the path). */
export const ScenariosTab = lazy(() => import("./ui/ScenariosTab"))
/** The Go live tab (`publish` in the path). */
export const PublishTab = lazy(() => import("./ui/PublishTab"))
