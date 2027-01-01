/**
 * "Translate" for button labels: drafts the empty language
 * tabs of a question's answers and extra buttons from their English words, through the builder's
 * translation (`POST /translate`). Drafts land in the tabs for the author to read and
 * fix before saving; a written label is never overwritten.
 */
import { useState } from "react"

import { useOptionalApi } from "@/shared/api/builder/api-context"
import { defined } from "@/shared/lib/defined"
import { isLanguageCode, languageTabs } from "@/shared/lib/languages"

/** Labels to translate: their English words and what each language has so far. */
export interface LabelSet {
  /** Label key → its English words. */
  english: Readonly<Record<string, string>>
  /** Language → label key → words written so far. */
  written: Readonly<Record<string, Readonly<Record<string, string>>>>
}

/** Language → keys still to draft (non-English languages, only labels with English words). */
export function missingLabels(
  set: LabelSet,
  languages: readonly string[],
): Record<string, string[]> {
  const out: Record<string, string[]> = {}

  for (const code of languages) {
    if (code === "en" || !isLanguageCode(code)) continue

    const keys = Object.keys(set.english).filter(
      (key) =>
        defined(set.english[key], "set.english[key]").trim() !== "" &&
        (set.written[code]?.[key] ?? "").trim() === "",
    )

    if (keys.length > 0) out[code] = keys
  }

  return out
}

/** Whether a translation is running, its last note, and how to start one. */
export interface TranslateState {
  busy: boolean
  note: { ok: boolean; text: string } | null
  /** Draft the missing labels; `apply` receives language → key → draft. */
  run: (request: {
    set: LabelSet
    languages: readonly string[]
    apply: (drafts: Record<string, Record<string, string>>) => void
  }) => Promise<void>
}

/** The languages' names, comma-joined ("Hindi, Tamil"). */
function languageNames(list: readonly string[]): string {
  return list.map((c) => languageTabs([c]).find((t) => t.code === c)?.name ?? c).join(", ")
}

/** Drafts the missing translations of a label set through the translation service. */
export function useTranslateLabels(): TranslateState {
  const api = useOptionalApi()
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<TranslateState["note"]>(null)
  const run: TranslateState["run"] = async ({ set, languages, apply }) => {
    const missing = missingLabels(set, languages)
    const codes = Object.keys(missing)

    if (codes.length === 0 || !api) return

    const keys = [...new Set(codes.flatMap((c) => defined(missing[c], "missing[c]")))]

    setBusy(true)
    setNote(null)
    const result = await api.translate({
      texts: keys.map((k) => defined(set.english[k], "set.english[k]")),
      from: "en",
      to: codes,
    })

    setBusy(false)

    if (!result.ok) {
      setNote({
        ok: false,
        text: `Could not translate: ${result.error.detail || "the translation service did not answer"}`,
      })

      return
    }

    const drafts: Record<string, Record<string, string>> = {}

    for (const code of codes) {
      const texts = result.data.translations[code] ?? []

      for (const key of defined(missing[code], "missing[code]")) {
        const draft = texts[keys.indexOf(key)]

        if (typeof draft === "string" && draft.trim() !== "")
          (drafts[code] ??= {})[key] = draft.trim()
      }
    }

    const filled = Object.keys(drafts)

    if (filled.length > 0) apply(drafts)

    const failed = codes.filter((c) => !filled.includes(c))

    setNote(
      filled.length > 0
        ? {
            ok: true,
            text: `Drafted ${languageNames(filled)}: read each tab and fix it before you save.${failed.length > 0 ? ` Not drafted: ${languageNames(failed)}.` : ""}`,
          }
        : {
            ok: false,
            text: `No draft came back for ${languageNames(failed)}; write them yourself.`,
          },
    )
  }

  return { busy, note, run }
}
