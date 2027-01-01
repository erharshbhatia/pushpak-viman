/**
 * Inline message: under every response field of a node
 * (RESPOND/INFORM message, question prompts, CHOOSE labels, HANDOFF summary and customer
 * message), "+ New message" creates a response named after the node (`<node>`, or
 * `<node>_<field>`, unique) and opens its template in place; a chosen response's template is
 * edited in place too (the settings template editor, with completion and filters). Choosing
 * an existing response stays the field's dropdown.
 */
import { useMemo } from "react"

import {
  useFilters,
  documentRefs,
  responseTemplate,
  setAt,
  type JsonPath,
  specContext,
  specParams,
} from "@/entities/flow"
import {
  templatePaths,
  type TemplateScope,
} from "@/pages/draft/model/settings/template-completions"
import { TemplateEditor } from "@/pages/draft/ui/settings/TemplateEditor"
import { Button } from "@/shared/ui/button"

import { useEditorEnv } from "../../../model/editors/env"
import { useInlineActions, type InlineActions } from "../../../model/editors/inline/actions"
import { newResponseId, withResponse } from "../../../model/editors/inline/model"

const RESPONSE_ID = /^[a-z][a-z0-9_]*$/

interface InlineMessageProps {
  /** The response id in the field now. */
  value: string
  /** The field's path in the node config (names the new response). */
  path: JsonPath
  onPick: (responseId: string) => void
  testId: string
}

/** Offered only where inline create is (the draft canvas); elsewhere nothing is rendered. */
export function InlineMessage(props: InlineMessageProps) {
  const inline = useInlineActions()

  return inline ? <InlineMessageEditor {...props} inline={inline} /> : null
}

function InlineMessageEditor({
  value,
  path,
  onPick,
  testId,
  inline,
}: InlineMessageProps & { inline: InlineActions }) {
  const env = useEditorEnv()
  const filters = useFilters()
  const refs = useMemo(() => documentRefs(env.spec), [env.spec])
  const scope: TemplateScope = useMemo(
    () => ({
      filters: filters.data ?? [],
      ctx: Object.keys(specContext(env.spec)),
      params: Object.keys(specParams(env.spec)),
      paths: templatePaths(env.spec, env.catalog.types),
    }),
    [filters.data, env.spec, env.catalog.types],
  )
  const known = value !== "" && refs.responses.includes(value)
  const template = known ? responseTemplate(env.spec, value) : null

  const create = () => {
    const id =
      value !== "" && !known && RESPONSE_ID.test(value)
        ? value
        : newResponseId({ nodeId: env.nodeId, path, taken: refs.responses })

    inline.editSpec((spec) => withResponse({ spec, id }))
    onPick(id)
  }

  return (
    <div className="inline-message">
      {!known && (
        <Button variant="outline" size="sm" data-testid={`${testId}-new`} onClick={create}>
          ＋ New message{value !== "" && RESPONSE_ID.test(value) ? ` '${value}'` : ""}
        </Button>
      )}
      {template && (
        <div className="template-inline" data-testid={`${testId}-template`}>
          <div className="text-xs leading-xs text-text-tertiary">
            Message <code>{value}</code> (also under Settings → Responses)
          </div>
          <TemplateEditor
            value={template.text}
            onChange={(text) =>
              inline.editSpec((spec) =>
                setAt({ root: spec, path: template.path.split("."), value: text }),
              )
            }
            document={env.spec}
            yamlPath={template.path}
            scope={scope}
            hideCheck
            testId={`${testId}-editor`}
          />
        </div>
      )}
    </div>
  )
}
