/** The scenario entity's public API: test scenarios, their fixtures, customers and recordings. Import it as `@/entities/scenario`. */
export { usePreviewOptions } from "./api/preview-options"
export {
  customerKey,
  customerOfWorld,
  customerText,
  defaultCustomer,
  describedCustomers,
  fixtureSummary,
  isRelevant,
  shownCustomers,
  withStoredFixtures,
  workflowCoverage,
} from "./model/customers"
export type { DescribedCustomer } from "./model/customers"
export { fixtureBase, parseFixture } from "./model/fixture"
export type { ScenarioFixture } from "./model/fixture"
export {
  buttonIdOf,
  forgetRecording,
  loadRecording,
  matchChoice,
  reconcileRecording,
  recordedStartOf,
  saveRecording,
  withAction,
} from "./model/recording"
export type { RecordedAction, Recording } from "./model/recording"
export {
  advanceText,
  ENTRY_KINDS,
  entryKind,
  typedText,
  firstPhrase,
  isGenerated,
  move,
  newEntry,
  newScenario,
  removeAt,
  replaceAt,
  scenarioId,
  scenarioIndexOf,
  scriptOf,
  TRAVERSAL_STATUSES,
} from "./model/scenario"
export type { EntryDefaults, EntryKind } from "./model/scenario"
export { ENTRY_NAMES } from "./model/entry-names"
export { STATUS_WORDS } from "./model/status-words"
export { inputFields, readInputs } from "./model/subgraph-inputs"
export type { InputField, InputValues } from "./model/subgraph-inputs"
