/**
 * The "Presets" menu next to a Formula: pick a common condition or value, fill its blanks
 * (fields from the picker, numbers, text), and insert the formula it builds.
 */
import { useState } from "react"

import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"

import { PRESETS, type Preset } from "../../model/values/presets"
import { FieldPicker, useTypeOf } from "./FieldPicker"

/** Every preset group: the default of `groups`, one array for every render. */
const ALL_GROUPS: readonly Preset["group"][] = ["condition", "value"]

/** The Presets button and its popover: pick a preset, fill its blanks, insert the formula. */
export function PresetsMenu({
  id,
  onInsert,
  locals,
  groups = ALL_GROUPS,
  testId,
}: {
  id: string
  onInsert: (source: string) => void
  locals?: readonly string[]
  groups?: readonly Preset["group"][]
  testId?: string | undefined
}) {
  const [open, setOpen] = useState(false)
  const [preset, setPreset] = useState<Preset | null>(null)
  const [args, setArgs] = useState<Record<string, string>>({})
  const typeOf = useTypeOf(locals)
  const close = () => {
    setOpen(false)
    setPreset(null)
    setArgs({})
  }

  return (
    <div className="presets">
      <Button
        variant="outline"
        size="sm"
        aria-expanded={open}
        data-testid={testId}
        onClick={() => (open ? close() : setOpen(true))}
      >
        Presets
      </Button>
      {open && (
        <dialog open className="presets-pop" aria-label="Presets">
          {preset === null ? (
            <ul>
              {PRESETS.flatMap((p) =>
                groups.includes(p.group)
                  ? [
                      <li key={p.id}>
                        <Button
                          variant="link"
                          size="sm"
                          data-testid={`preset-${p.id}`}
                          onClick={() => setPreset(p)}
                        >
                          {p.label}
                        </Button>{" "}
                        <span className="text-xs leading-xs text-text-tertiary">{p.group}</span>
                      </li>,
                    ]
                  : [],
              )}
            </ul>
          ) : (
            <div className="presets-form">
              <strong>{preset.label}</strong>
              {preset.blanks.map((blank) => (
                <label key={blank.name} className="presets-blank">
                  <span>{blank.label}</span>
                  {blank.kind === "field" ? (
                    <FieldPicker
                      id={`${id}-preset-${blank.name}`}
                      value={args[blank.name] ?? ""}
                      locals={locals ?? []}
                      testId={`preset-blank-${blank.name}`}
                      onChange={(v) => setArgs({ ...args, [blank.name]: v })}
                    />
                  ) : (
                    <Input
                      className="font-regular"
                      type={blank.kind === "number" ? "number" : "text"}
                      value={args[blank.name] ?? ""}
                      placeholder={blank.placeholder}
                      data-testid={`preset-blank-${blank.name}`}
                      onChange={(e) => setArgs({ ...args, [blank.name]: e.target.value })}
                    />
                  )}
                </label>
              ))}
              {preset.blanks.some((b) => b.kind === "template") && (
                <div className="text-xs leading-xs text-text-tertiary">
                  Put a field in double braces, e.g. {"{{ctx.name}}"}.
                </div>
              )}
              <code className="presets-preview">{preset.build(args, typeOf)}</code>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                <Button
                  variant="outline"
                  size="sm"
                  data-testid="preset-insert"
                  disabled={preset.blanks.some((b) => b.kind === "field" && !args[b.name])}
                  onClick={() => {
                    onInsert(preset.build(args, typeOf))
                    close()
                  }}
                >
                  Insert
                </Button>
                <Button variant="outline" size="sm" onClick={() => setPreset(null)}>
                  Back
                </Button>
              </div>
            </div>
          )}
        </dialog>
      )}
    </div>
  )
}
