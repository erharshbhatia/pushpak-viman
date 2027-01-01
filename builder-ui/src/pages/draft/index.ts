/**
 * `/graphs/:graphId/draft` (the draft editor and its start screens) and `/new` (start a new
 * workflow). The editor's tabs load lazily from `./tabs` (app/router).
 */

/** The draft editor route, `/graphs/:graphId/draft`. */
export { DraftLayout } from "./ui/DraftLayout"
/** The New workflow page, `/new`. */
export { NewGraphPage } from "./ui/NewGraphPage"
