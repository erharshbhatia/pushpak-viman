/**
 * One finding in plain words: only
 * the sentence is shown, with nodes called by their names when `names` is given and fields,
 * settings and messages by theirs when `words` is. The code and the engine's message
 * stay in `data-code` and `data-detail` for a developer; no tooltip shows them.
 */
import {
  plainDiagnostic,
  type DiagnosticLike,
  type FindingWords,
  type NodeNames,
} from "@/entities/flow/model/plain-errors"

export function PlainDiagnostic({
  d,
  source,
  names,
  words,
}: {
  d: DiagnosticLike
  source?: string | null
  names?: NodeNames
  words?: FindingWords
}) {
  const plain = plainDiagnostic({ d, source, names, words })

  return (
    <span className="plain-diagnostic" data-code={plain.code} data-detail={plain.detail}>
      <span className="plain-sentence">{plain.sentence}</span>
    </span>
  )
}
