/**
 * The languages a message or an example can be written in: picked from a list that stores the
 * proper code (`en`, `hi`, `bn`), never typed. The
 * runtime picks a template by code and falls back to `en` (response/templates.py), so a key
 * like `Hindi` or `en_2` silently never matches. Engine-generic: no tenant words. Pure.
 */

/** A language a message can be written in. */
export interface Language {
  code: string
  /** The language's own name, as its speakers read it. */
  native: string
  /** The English name. */
  english: string
}

/** The languages the console offers, in the order the pickers list them. */
export const LANGUAGES: readonly Language[] = [
  { code: "en", native: "English", english: "English" },
  { code: "hi", native: "हिन्दी", english: "Hindi" },
  { code: "bn", native: "বাংলা", english: "Bengali" },
]

const BY_CODE = new Map(LANGUAGES.map((l) => [l.code, l]))

/** Whether `code` is one of the offered language codes. */
export function isLanguageCode(code: string): boolean {
  return BY_CODE.has(code)
}

/** How a language key reads: `हिन्दी (Hindi)`, `English`; an unknown key as itself. */
export function languageLabel(code: string): string {
  const language = BY_CODE.get(code)

  if (!language) return code

  return language.native === language.english
    ? language.native
    : `${language.native} (${language.english})`
}

/** The languages not yet used, in list order (what "Add a language" offers). */
export function languagesToAdd(present: Iterable<string>): Language[] {
  const used = new Set(present)

  return LANGUAGES.filter((l) => !used.has(l.code))
}

/** Keys that are not a known language code (shown with a plain warning). */
export function unknownLanguages(keys: Iterable<string>): string[] {
  return [...keys].filter((key) => !isLanguageCode(key))
}

/** One language tab on a message: its code and how it reads. */
export interface LanguageTab {
  code: string
  name: string
}

/**
 * The tabs of a message or a question's answers: every language in
 * the shared list, then any other key the text already has (shown as typed, so it can be fixed).
 */
export function languageTabs(present: readonly string[]): LanguageTab[] {
  return [
    ...LANGUAGES.map((l) => ({ code: l.code, name: languageLabel(l.code) })),
    ...present.flatMap((code) => (isLanguageCode(code) ? [] : [{ code, name: code }])),
  ]
}
