/** A tapped answer in words, and the button a typed tap stores. Pure. */
import { nodeName } from "@/entities/flow"

/** An offered button: the id a tap stores and the words it shows. */
export interface TapOption {
  value: string
  label: string
}

/** A tapped button's value as words: `yes` → "Yes", `choice.voltage_problem` → "Voltage problem". */
export function answerWords(button: string): string {
  return nodeName(button.replace(/^choice\./, "").replace(/^menu\./, ""))
}

/** The words a tap shows: the offered button's label, else the answer in words. */
export function tapText(button: string, options: readonly TapOption[]): string {
  if (!button) return ""

  return options.find((o) => o.value === button)?.label ?? answerWords(button)
}

/** The button a typed tap stores: the offered button with that label, else the text as typed. */
export function tapValue(text: string, options: readonly TapOption[]): string {
  const typed = text.trim().toLowerCase()
  const found = options.find(
    (o) => o.label.trim().toLowerCase() === typed || o.value.toLowerCase() === typed,
  )

  return found ? found.value : text
}
