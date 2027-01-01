/**
 * Help lines without engine references: spec section numbers ("§4",
 * "(graph-format §4)") and validation codes ("(V009)") are dropped from help shown next to a
 * field. The codes stay in the help drawer and in diagnostics. Pure.
 */
const SECTION_REF = /\s*\((?:see\s+)?(?:graph-format\s*)?§[\d.\-–§ ,]+\)/g
const BARE_SECTION_REF = /\s*(?:graph-format\s*)?§[\d.\-–]+/g
const CODE_REF = /\s*\([VB]\d{3}(?:[,/ ]+[VB]\d{3})*\)/g
const SPACE_BEFORE_MARK = / +([.,;:])/g

/** `text` without spec section numbers and validation codes. */
export function plainHelp(text: string): string
export function plainHelp(text: string | undefined): string | undefined
export function plainHelp(text: string | undefined): string | undefined {
  if (text === undefined) return undefined

  return text
    .replace(SECTION_REF, "")
    .replace(BARE_SECTION_REF, "")
    .replace(CODE_REF, "")
    .replace(SPACE_BEFORE_MARK, "$1")
}
