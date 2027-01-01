/**
 * The Settings tab body: one page with three blocks an
 * author reads in plain words, then Advanced, collapsed.
 *
 * 1. About: name, what it does, owner.
 * 2. How customers start this (root graphs): what the customer wants, what they might say, the
 *    main-menu label (stored in the spec, `intents[].menu_label`). Reusable parts say
 *    other workflows start them.
 * 3. Where and when: the channels checklist, how long to wait for a reply, and what happens
 *    when a question gets no answer.
 *
 * Content that saves but would not work is listed in plain words at the top. Inside the draft
 * editor the blocks edit the session's working copy, so unsaved settings count in the
 * editor's dirty state and survive switching tabs. Edits change only their section's key; every
 * other key of the document (nodes, entry, keys this UI does not know) is kept as it is.
 */
import { useMemo, type ReactNode } from "react"

import {
  useFilters,
  useGraphSchema,
  useNamedTypes,
  useTenantChannels,
  specNodeNames,
  revertSettings,
  SECTIONS,
  settingsPart,
  PRIMITIVE_TYPES,
  useNodeVocabulary,
  nodeIds as specNodeIds,
} from "@/entities/flow"
import { useDraftSaveSeam } from "@/pages/draft/model/draft-session"
import type { DraftWithEtag } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { asObject, canonical } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"

import { contentWarnings, type WarningArea } from "../../model/settings/content-warnings"
import { useDraftPart, useDraftPatchSave, useReloadDraft } from "../../model/settings/draft-save"
import { LEGACY_MENU_LABELS_KEY, migrateMenuLabels } from "../../model/settings/menu-labels"
import { AdvancedSettings, PartInterface } from "./AdvancedSettings"
import { IntentsPanel } from "./panels/DataPanels"
import { ExpiryPanel } from "./panels/ExpiryPanel"
import { ChannelsPanel, GeneralPanel, ReplyWaitPanel } from "./panels/GeneralPanels"
import type { SettingsScope } from "./panels/props"

import "./settings.css"

/** Top-level keys the blocks (or the canvas) own; anything else is shown as kept as-is. */
const KNOWN_KEYS = new Set<string>([...SECTIONS, "entry", "nodes"])

/** The Settings tab body for the open draft, fresh for each revision. */
export function SettingsEditor({ graphId, draft }: { graphId: string; draft: DraftWithEtag }) {
  // A new revision (saved here or elsewhere) starts a fresh working copy.
  return <SettingsForm key={draft.draft.revision} graphId={graphId} draft={draft} />
}

function SettingsForm({ graphId, draft }: { graphId: string; draft: DraftWithEtag }) {
  // The draft as loaded, with older layout menu labels moved into the spec, as the
  // draft session's working copy has it, so "Undo these changes" keeps them.
  const loaded = useMemo(
    () => migrateMenuLabels({ spec: draft.draft.spec, layout: draft.draft.layout }).spec,
    [draft.draft.spec, draft.draft.layout],
  )
  const { value: current, set: setCurrent } = useDraftPart({ graphId, draft, part: "spec" })
  const save = useDraftPatchSave(graphId, draft)
  const reload = useReloadDraft(graphId)
  const schema = useGraphSchema()
  const filters = useFilters()
  const named = useNamedTypes()
  const channels = useTenantChannels()
  const seam = useDraftSaveSeam(graphId)
  const vocabulary = useNodeVocabulary()

  const layoutNow = seam ? (seam.working.layout ?? null) : draft.draft.layout
  // A draft saved with menu labels in its layout has them moved into the spec on save;
  // the draft session already moved them into the working copy when it loaded.
  const legacyLabels = asObject(layoutNow)[LEGACY_MENU_LABELS_KEY] !== undefined
  const dirty = canonical(settingsPart(current)) !== canonical(settingsPart(loaded)) || legacyLabels

  const scope: SettingsScope = useMemo(() => {
    const nodeIds = specNodeIds(current)

    return {
      graphId,
      kind: draft.draft.kind,
      schema: schema.data,
      filters: filters.data ?? [],
      typeOptions: [
        ...PRIMITIVE_TYPES,
        ...(named.data ?? []).map((t) => t.name),
        ...Object.keys(asObject(current.types)).map((t) => `local.${t}`),
      ],
      nodeIds,
      // Every node by its one name: never its id.
      nodeNames: Object.fromEntries(specNodeNames(current, vocabulary)),
      channels,
    }
  }, [
    graphId,
    draft.draft.kind,
    schema.data,
    filters.data,
    named.data,
    current,
    vocabulary,
    channels,
  ])

  const warnings = useMemo(() => contentWarnings(current, channels), [current, channels])
  const unknownKeys = Object.keys(current).filter((k) => !KNOWN_KEYS.has(k))
  const conflict = isApiError(save.error) && save.error.status === 409
  const root = draft.draft.kind === "ROOT"
  const props = { spec: current, onChange: setCurrent, scope }

  return (
    <div className="settings-page legacy-kit">
      <div className="settings-main settings-single">
        <div className="settings-savebar" data-testid="settings-savebar">
          <Button
            size="sm"
            data-testid="settings-save"
            disabled={!dirty || save.isPending}
            onClick={() => save.mutate(migrateMenuLabels({ spec: current, layout: layoutNow }))}
          >
            {save.isPending ? "Saving…" : "Save draft"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!dirty || save.isPending}
            onClick={() => setCurrent(revertSettings({ current, loaded }))}
          >
            Undo these changes
          </Button>
          <span
            className="status"
            data-testid="settings-status"
            data-revision={draft.draft.revision}
          >
            {dirty ? "Unsaved changes" : "Saved"}
          </span>
        </div>
        {save.isError && conflict ? (
          <div className="alert" role="alert">
            Someone saved this draft after you loaded it, so your change was not saved.{" "}
            <Button variant="outline" size="sm" onClick={() => void reload()}>
              Reload the draft
            </Button>{" "}
            (your unsaved settings are discarded).
          </div>
        ) : null}
        {save.isError && !conflict ? (
          <ErrorAlert error={save.error} title="Could not save the settings" />
        ) : null}
        {warnings.length > 0 && (
          <output className="settings-warnings block" data-testid="settings-warnings">
            <strong>Check before going live</strong>
            <ul>
              {textKeys(warnings, (w) => `${w.area}:${w.message}`).map(([key, w]) => (
                <li key={key} data-area={w.area}>
                  {AREA_NAMES[w.area]}: {w.message}
                </li>
              ))}
            </ul>
          </output>
        )}

        <Block title="About" testId="settings-about">
          <GeneralPanel {...props} />
        </Block>

        <Block title="How customers start this" testId="settings-start">
          {root ? (
            <IntentsPanel {...props} />
          ) : (
            <>
              <p className="text-text-tertiary">
                This is a reusable part: other workflows start it when they reach it, so customers
                never start it directly.
              </p>
              <PartInterface spec={current} />
            </>
          )}
        </Block>

        <Block title="Where and when" testId="settings-where">
          {root ? (
            <>
              <ChannelsPanel {...props} />
              <ReplyWaitPanel {...props} />
              <ExpiryPanel {...props} />
            </>
          ) : (
            <p className="text-text-tertiary">It runs wherever the workflow that uses it runs.</p>
          )}
        </Block>

        <AdvancedSettings {...props} unknownKeys={unknownKeys} />
      </div>
    </div>
  )
}

const AREA_NAMES = {
  start: "How customers start this",
  where: "Where and when",
  messages: "Messages",
} satisfies Record<WarningArea, string>

function Block({
  title,
  testId,
  children,
}: {
  title: string
  testId: string
  children: ReactNode
}) {
  return (
    <section
      className="settings-panel settings-block m-0 flex flex-col gap-3.5 rounded-lg border border-border bg-surface px-5 pt-4.5 pb-5"
      aria-label={title}
      data-testid={testId}
    >
      <h2 className="m-0 text-[15px] leading-5 font-semibold text-text">{title}</h2>
      {children}
    </section>
  )
}
