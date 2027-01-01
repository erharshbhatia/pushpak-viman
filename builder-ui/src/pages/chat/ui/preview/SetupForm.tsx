/**
 * The test chat setup's form: the customer, the channel and how the customer
 * opens for a root target, or the typed inputs and an optional caller for a subgraph; it starts
 * at once with the defaults for `autostart`.
 */
import { PlayIcon } from "@phosphor-icons/react"
import { useEffect, useId, useMemo, useRef, useState } from "react"

import { inputFields, readInputs, type InputValues } from "@/entities/scenario"
import type {
  GraphOverview,
  PreviewCreate,
  PreviewOptions,
  PreviewStarted,
} from "@/shared/api/builder/dto"
import { useLatest } from "@/shared/hooks/use-latest"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

import { useCloseOldestPreview, useCreatePreview } from "../../api/preview-queries"
import { randomUserKey } from "../../lib/user-key"
import { intentIds } from "../../model/intent-ids"
import { openingText } from "../../model/opening"
import { apiTarget, type PreviewChatTarget } from "../../model/preview-target"
import { authorChannels, channelLabel } from "../../model/setup-channels"
import { canAutostartMode, requestForMode, testChatMode } from "../../model/test-chat-mode"
import { useCallers } from "../../model/use-callers"
import { useSetupCustomer } from "../../model/use-setup-customer"
import type { ReadySubject } from "../../model/use-setup-subject"
import { error as errorText, note } from "../chat-look"
import { CustomerPicker } from "../CustomerPicker"
import { PreviewRefusal } from "./PreviewRefusal"
import { fieldLabel } from "./setup-look"
import { SubgraphInputs } from "./SubgraphInputs"
import { TestChatNotice } from "./TestChatNotice"

/** Settings carried from a running preview into "Restart with other settings". */
export interface SetupDefaults {
  channel?: string
  fixture?: string | null
  userKey?: string | null
}

/** The setup form for a loaded version or draft: pick who, where and how, then start. */
export function SetupForm({
  target,
  subject,
  graphs,
  options,
  autostart,
  defaults,
  onStarted,
}: {
  target: PreviewChatTarget
  subject: ReadySubject
  graphs: readonly GraphOverview[]
  options: PreviewOptions
  autostart: boolean
  defaults?: SetupDefaults
  onStarted: (started: PreviewStarted, request: PreviewCreate) => void
}) {
  const create = useCreatePreview()
  const closeOldest = useCloseOldestPreview()
  const [via, setVia] = useState("")
  const isSubgraph = subject.kind === "SUBGRAPH"
  const mode = testChatMode({ options, spec: subject.spec, viaCaller: Boolean(via) })
  const connected = mode === "connected"
  const channels = authorChannels(connected ? (options.connected_channels ?? []) : options.channels)
  const [channel, setChannel] = useState(defaults?.channel ?? channels[0] ?? "web")
  const [channelKey] = useState(() => randomUserKey())
  const [modeError, setModeError] = useState<string | null>(null)
  const { all, first, showAll, setShowAll, customer, setCustomer, fixture, userKey, shown } =
    useSetupCustomer({ options, spec: subject.spec, carried: defaults })
  const [values, setValues] = useState<InputValues>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const intents = useMemo(
    () => (isSubgraph ? [] : intentIds(subject.spec)),
    [isSubgraph, subject.spec],
  )
  const [start, setStart] = useState(intents[0] ?? "")
  const fields = useMemo(
    () => (isSubgraph ? inputFields(subject.spec) : []),
    [isSubgraph, subject.spec],
  )
  const callers = useCallers(isSubgraph ? subject.pinnedRef : null, graphs)
  const channelId = useId()
  const startId = useId()

  // "Chat with this": start at once with the defaults, once, unless inputs must be typed first.
  const autostarted = useRef(false)

  const needsInputs = fields.some((f) => f.required && f.widget.kind !== "bool")
  const autostartable = autostart && !needsInputs && canAutostartMode(mode, options)
  // Read when the chat starts, so a re-render alone never starts it.
  const startWithDefaults = useLatest(() => {
    const body: PreviewCreate = {
      target: apiTarget(target, subject.revision),
      channel: channels[0] ?? "web",
    }

    if (first) {
      body.fixture = first.fixture
      body.user_key = first.userKey
    }

    // The customer opens with what they want (the first way to start), not a greeting.
    if (!isSubgraph && intents[0]) body.start = { intent: intents[0] }

    if (isSubgraph) body.inputs = {}

    create.mutate(body, { onSuccess: (started) => onStarted(started, body) })
  })

  useEffect(() => {
    if (!autostartable || autostarted.current) return

    autostarted.current = true
    startWithDefaults.current()
  }, [autostartable, startWithDefaults])

  const request = (): PreviewCreate | null => {
    const body: PreviewCreate = { target: apiTarget(target, subject.revision), channel }

    if (fixture) body.fixture = fixture

    if (userKey) body.user_key = userKey

    if (!isSubgraph && start) body.start = { intent: start }

    if (isSubgraph) {
      const read = readInputs(fields, values)

      if (!read.ok) {
        setErrors(read.errors)

        return null
      }

      setErrors({})
      body.inputs = read.inputs

      if (via) body.via = { caller: via }
    }

    const selected = requestForMode({ request: body, mode, channelKey, options })

    setModeError(selected.ok ? null : selected.reason)

    return selected.ok ? selected.request : null
  }
  const submit = () => {
    const body = request()

    if (!body) return

    create.mutate(body, { onSuccess: (started) => onStarted(started, body) })
  }
  const closeOldestAndStart = async () => {
    const closed = await closeOldest()

    if (closed) submit()
  }

  return (
    <form
      className="flex flex-col gap-4.5"
      onSubmit={(event) => {
        event.preventDefault()
        submit()
      }}
    >
      {subject.retired && (
        <output className={note.warning} data-testid="preview-retired">
          This version is retired and stays retired: the test chat runs a copy of it, so you can
          compare it with what runs today.
        </output>
      )}
      {target.kind === "draft" && (
        <p
          className="text-sm leading-sm text-text-secondary"
          data-testid="preview-revision"
          title={`revision ${subject.revision ?? ""}`}
        >
          Uses your latest saved changes.
        </p>
      )}
      <TestChatNotice mode={mode} />
      {!connected && !options.configured && (
        <p className={note.danger} role="alert">
          This workflow's connections are not supported for test chat on this server.
        </p>
      )}
      <div className="flex flex-wrap items-end gap-4">
        {!connected && (
          <CustomerPicker
            label="Test customer"
            customers={shown}
            value={customer}
            onChange={setCustomer}
            other={
              shown.length === 0 || customer === ""
                ? "A customer with nothing special on record"
                : undefined
            }
            showAll={
              all.some((c) => c.relevant === true)
                ? { checked: showAll, onChange: setShowAll }
                : undefined
            }
          />
        )}
        <label htmlFor={channelId} className={cn(fieldLabel, "flex w-[200px] flex-col gap-1.5")}>
          Channel
          <OptionSelect
            id={channelId}
            aria-label="Channel"
            className="w-full font-regular"
            value={channel}
            options={channels.map((c) => ({ value: c, label: channelLabel(c) }))}
            onValueChange={setChannel}
          />
        </label>
        {!isSubgraph && (
          <label
            htmlFor={startId}
            className={cn(fieldLabel, "flex min-w-[300px] flex-[3] flex-col gap-1.5")}
          >
            Customer opens with
            <OptionSelect
              id={startId}
              aria-label="Customer opens with"
              className="w-full font-regular"
              value={start}
              options={[
                ...intents.map((intent) => ({
                  value: intent,
                  label: openingText(subject.spec, intent),
                })),
                { value: "", label: "Hello (the bot greets first)" },
              ]}
              onValueChange={setStart}
            />
          </label>
        )}
      </div>
      {modeError && (
        <p className={errorText} role="alert">
          {modeError}
        </p>
      )}
      {isSubgraph && (
        <SubgraphInputs
          fields={fields}
          values={values}
          errors={errors}
          onChange={setValues}
          callers={callers}
          via={via}
          onVia={setVia}
          pinnedRef={subject.pinnedRef}
        />
      )}
      <p className="flex">
        <Button type="submit" disabled={create.isPending || (!connected && !options.configured)}>
          <PlayIcon aria-hidden="true" weight="fill" className="size-3.5" />
          {create.isPending ? "Starting…" : "Start the test chat"}
        </Button>
      </p>
      {create.isError && (
        <PreviewRefusal
          error={create.error}
          title="The test chat did not start"
          onCloseOldest={() => void closeOldestAndStart()}
          graphId={target.graphId}
          spec={subject.spec}
        />
      )}
    </form>
  )
}
