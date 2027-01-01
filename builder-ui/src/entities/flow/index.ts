/** The flow entity's public API: a workflow graph's document, names, words, checks and catalog. Import it as `@/entities/flow`; the files behind it are internal. */
export { useCatalog } from "./api/catalog"
export { useEditorCatalog } from "./api/editor-catalog"
export type { EditorCatalog } from "./api/editor-catalog"
export {
  useFieldCheck,
  useFilters,
  useGraphSchema,
  useNamedTypes,
  useTenantChannels,
} from "./api/settings-queries"
export { useToolsByName } from "./api/tools-by-name"
export { readLabelMap, readLabelsTemplate } from "./model/answer-labels"
export { freeSpot, mergeBroken, stillBroken } from "./model/canvas-edits"
export type { NodeLike } from "./model/canvas-edits"
export type { NodeProperties, Point } from "./model/canvas-node"
export { formsOf } from "./model/catalog"
export type { BuilderCatalog, Forms } from "./model/catalog"
export { configuredExits, exitTitle, prefixHelp } from "./model/catalog-exits"
export { friendlyOf, groupRank } from "./model/catalog-friendly"
export {
  FIELD_PATH,
  NUMBER_LITERAL,
  PARAM_PATH,
  parseStringList,
  parseStringLiteral,
  quoteString,
  stringListLiteral,
} from "./model/cel-literal"
export { cardsSaying, SECTION_WORDS } from "./model/change-words"
export {
  authorChannels,
  channelLabel,
  isOffered,
  toggleChannel,
  unknownChannels,
} from "./model/channels"
export { copyName } from "./model/clipboard"
export type { CopiedNode } from "./model/clipboard"
export type {
  CompareOp,
  CompareRule,
  Condition,
  DurationSpec,
  ExistsRule,
  Group,
  InRule,
  ItemsRule,
  Literal,
  MatchesRule,
  MemberRule,
  Operand,
  Parsed,
  Rule,
  SizeRule,
  TimeRule,
  TruthyRule,
  WithinRule,
} from "./model/condition/ast"
export { describeCondition, durationWords } from "./model/condition/describe"
export {
  addRow,
  asRoot,
  emptyRoot,
  firstRow,
  removeAt,
  replaceRule,
  setJoin,
} from "./model/condition/edit"
export type { Position } from "./model/condition/edit"
export {
  defaultOperator,
  elementType,
  emptyRule,
  enumValues,
  fieldEntry,
  fieldLabel,
  fieldType,
  fixedValues,
  ITEM_VARIABLE,
  itemFields,
  literalFor,
  literalText,
  operatorOf,
  OPERATORS,
  operatorsFor,
  typeHint,
  typeKind,
  withField,
  withOperator,
} from "./model/condition/fields"
export type { OperatorId, OperatorInfo, TypeKind } from "./model/condition/fields"
export {
  conditionOf,
  parseCel,
  parseCondition,
  parseFieldPath,
  unparen,
} from "./model/condition/parse"
export type { Expr } from "./model/condition/parse"
export { PATTERN_PRESETS, patternPreset } from "./model/condition/patterns"
export type { PatternPreset } from "./model/condition/patterns"
export {
  conditionComplete,
  finishedPart,
  isComplete,
  NUMBER_TEXT,
  printCondition,
  printDuration,
  printLiteral,
  printOperand,
} from "./model/condition/print"
export type { ConnectChoice } from "./model/connect"
export { declaredConnectors, toolsUsed, withDerivedConnectors } from "./model/connectors"
export type { ConnectorCatalog } from "./model/connectors"
export {
  CONVERSATION_END,
  CONVERSATION_END_TITLE,
  conversationEndConfig,
  isConversationEnd,
  offersConversationEnd,
} from "./model/conversation-end"
export { coverageEdgeStates, coverageView, edgeRefFromId } from "./model/coverage"
export type { CoverageState } from "./model/coverage"
export {
  ctxSlots,
  dataScope,
  documentRefs,
  LOCAL_NAMES,
  responseTemplate,
  tokenAt,
} from "./model/data-scope"
export type { NamedTypeFields, ScopeEntry } from "./model/data-scope"
export {
  chipLabel,
  codedDetails,
  GROUP_TITLES,
  insertableDetails,
  isDeclared,
  newSlotName,
  pathName,
  sayInWords,
  undeclaredPaths,
  withRememberedSlot,
} from "./model/details/details"
export type { DetailGroup, DetailItem, DetailType } from "./model/details/details"
export { detailSource, parseTemplate, partSource } from "./model/details/template"
export type { TemplatePart } from "./model/details/template"
export { countEdges, countNodes, diffDocuments, isEmptyDiff, joinPath } from "./model/diff"
export type {
  BranchChange,
  ChangeKind,
  DiffCounts,
  EdgeDiff,
  FieldChange,
  GraphDiff,
  NodeDiff,
} from "./model/diff"
export { diffOverlay } from "./model/diff-overlay"
export {
  documentToCanvas,
  LAYOUT_DIRECTION,
  LAYOUT_FORMAT,
  nodeConfigOf,
  nodeIdOfPath,
  nodePropertiesOf,
} from "./model/document"
export {
  bestUnit,
  describeSeconds,
  DURATION_UNITS,
  durationVerb,
  literalSeconds,
  readDuration,
  UNIT_LABELS,
  writeAmount,
} from "./model/duration"
export type { DurationUnit } from "./model/duration"
export { agentTools, withBind } from "./model/agent-tools"
export { entryOf, makeStart } from "./model/entry"
export { canTimeOut, exitText, orderExits } from "./model/exit-plan"
export {
  celValue,
  cleared,
  freeKey,
  intOrExprValue,
  numberValue,
  stringsOf,
  textOf,
  textValue,
} from "./model/field-values"
export { anchorFindings, countWords, findingCounts, structureOnly } from "./model/findings"
export {
  addNextNode,
  addNode,
  clearFlowPositions,
  connectExit,
  copyOf,
  deleteNodes,
  edgesJson,
  exitOfEdgeId,
  exitTarget,
  flowPositions,
  incomingOf,
  insertNodeBefore,
  moveNodes,
  nodePropertiesIn,
  outgoingOf,
  pasteCopied,
  removeExits,
  retargetExits,
  setNodeTitle,
  settingsKey,
  withFlowPositions,
  withNodeProperties,
  withOutgoing,
} from "./model/flow-edits"
export type { FlowCopy, NewNode } from "./model/flow-edits"
export { rootCanvasNode } from "./model/frame-focus"
export { graphTitle, kindGroup, startedBy, workflowNamed } from "./model/graph-names"
export { parseTargetRef } from "./model/graph-ref"
export type { GraphRefLink } from "./model/graph-ref"
export { answerExits, CHOICE_PREFIX, handleCatalog, handlesFor } from "./model/handles"
export {
  diagnosticsHighlight,
  highlightTally,
  NO_HIGHLIGHT,
  tallyWords,
  withPath,
} from "./model/highlight"
export type { CanvasHighlight, HighlightKind, NodeHighlight } from "./model/highlight"
export {
  graphIdFromName,
  humanize as humanizeId,
  intentIdFromName,
  labelOfButton,
  newWorkflowIntentId,
  nodeIdFromName,
  slugify,
  uniqueId as uniqueMachineId,
} from "./model/ids"
export { nodeFields, outEdges, pretty, sectionSummaries, subgraphUses } from "./model/inspect"
export type { SectionSummary } from "./model/inspect"
export {
  addIntent,
  examplesOf,
  INTENT_ID,
  MENU_LABEL_LANGUAGE,
  menuButtonOf,
  menuLabelOf,
  menuLabelsOf,
  nameOf,
  renameIntent,
  storedMenuLabel,
  withExamples,
  withMenuButton,
  withMenuLabel,
  withMenuLabelIn,
  withoutLanguage,
} from "./model/intents"
export { getAt, renameKey, setAt, yamlPathOf } from "./model/json-path"
export type { JsonPath } from "./model/json-path"
export { recordReport, runKey, useLastRuns } from "./model/last-run"
export { readExtras } from "./model/layout-extras"
export { menuIntent, menuLabel, menuStartWords } from "./model/menu-start"
export { isGeneratedId, isOwnSlot, isPlaceholderName, ownResultWords } from "./model/name-words"
export {
  graphTitle as graphTitleFor,
  humanize,
  labelOf,
  nodeName,
  nodeNameIn,
  outcomeLabel,
  personName,
  refGraphId,
  shortDate,
} from "./model/names"
export { newStepName, QUICK_KINDS } from "./model/new-step-name"
export {
  nodeNameIn as storyNodeNameIn,
  nodeNamesOf,
  specNodeNames,
  withNodeTitles,
} from "./model/node-names"
export { displayNameOf, TITLE_PROPERTY, titleOf } from "./model/node-title"
export { NODE_SUMMARIES, NODE_TYPES } from "./model/node-types"
export type { NodeTypeName } from "./model/node-types"
export {
  addBranch,
  addElse,
  addLabel,
  branchProblems,
  isElse,
  moveBranch,
  removeBranch,
  removeLabel,
  setTarget,
  setWhen,
  simplify,
} from "./model/outgoing"
export type { OutgoingLabel, OutgoingTarget } from "./model/outgoing"
export { paletteTip } from "./model/palette"
export {
  canvasEdgeCandidates,
  exitsOf,
  extendRoute,
  pathFromCoverage,
  pathFromScenario,
  pathFromVisits,
  pathMarks,
  routeStart,
  visiblePathNode,
} from "./model/path"
export type { EdgeLookup, PathStep } from "./model/path"
export { groupByNode, nodeFieldPath, plainDiagnostic } from "./model/plain-errors"
export type { FindingWords, NodeNames } from "./model/plain-errors"
export { humanise, plainPath, slugOf, uniqueId } from "./model/plain-words"
export { retarget } from "./model/reconnect"
export {
  changesOf,
  cutValue,
  insideMarks,
  insideVisits,
  keyValue,
  marksOf,
  markWords,
  ownVisits,
  RUN_WORDS,
  upTo,
  visitDetails,
} from "./model/run"
export type { RunMark, RunView, RunVisit } from "./model/run"
export type { FieldPlan } from "./model/schema-form"
export { fieldInfo } from "./model/schema-info"
export type { FieldInfo } from "./model/schema-info"
export { labelOfPath, typeIndex, valueLabelsOf, wordScope } from "./model/scope-words"
export type { ScopeVocabulary, WordedField } from "./model/scope-words"
export {
  freshKey,
  listSection,
  mapSection,
  numberFromText,
  paramFromText,
  paramKind,
  removeEntry,
  renameEntry,
  revertSettings,
  SECTIONS,
  setField,
  settingsPart,
  splitLines,
  splitList,
  stringList,
  withKey,
} from "./model/sections"
export type { ParamKind, SectionKey } from "./model/sections"
export { FRESHNESS_CLASSES, PRIMITIVE_TYPES, SECTION_HELP } from "./model/settings-help"
export { flowFacts, flowRefsOf, NO_FLOW_FACTS, slotFlowAt, slotFlows } from "./model/slot-flow"
export type { FlowFacts } from "./model/slot-flow"
export { mainPath } from "./model/spine"
export type { MainPath, SpineEdge, SpineNode } from "./model/spine"
export {
  dominators,
  mergeWithNext,
  moveToStage,
  renameStage,
  resolveStages,
  sameStages,
  splitStage,
  stageIndex,
  stageSummary,
  stageTitle,
} from "./model/stages"
export type { Stage, StageEdge, StageGraph, StageNode } from "./model/stages"
export {
  callbacksOf,
  eventKeyRef,
  keyOfLink,
  linkForWait,
  linkOfSource,
  updateLinks,
  upstreamOf,
} from "./model/status-updates"
export type { UpdateLink } from "./model/status-updates"
export { exitOptions, isFailureExit, nodesOf, stepExits, storyOfNode } from "./model/step-exits"
export type { ExitOption, StepExit } from "./model/step-exits"
export { NO_VOCABULARY, ownTitle, responseText, storyDoc } from "./model/story"
export type { Story, StoryNode, StoryVocabulary } from "./model/story"
export { suggestionPath } from "./model/suggestion-path"
export { useNodeVocabulary, useSpecNodeNames } from "./model/use-node-names"
export { vocabularyFrom } from "./model/vocabulary"
export {
  edgeTarget,
  hasNode,
  nodeIds,
  specContext,
  specDefaults,
  specHeader,
  specNode,
  specNodes,
  specParams,
  specPrompts,
  specResponse,
  specResponses,
  specSlot,
  targetsOf,
  type EdgeTarget,
  type GraphHeader,
  type GuardedTarget,
  type NodeSpec,
} from "./model/spec"
export { humanise as humaniseCode, pathWords } from "./model/words"
export { Diagnostics } from "./ui/Diagnostics"
export { PlainDiagnostic } from "./ui/PlainDiagnostic"
