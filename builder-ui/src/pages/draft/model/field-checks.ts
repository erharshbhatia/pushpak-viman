/**
 * The live checks a node panel's expression and message fields run (`POST /validate/expression`,
 * `POST /validate/template`) against the working document, shared by the old and the flow canvas
 * tabs.
 */
import { useCallback } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { ExpressionCheck, FieldCheck, TemplateCheck } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import type { JsonObject } from "@/shared/lib/json"

/** The live checks for a node panel's expression and message fields. */
export interface FieldChecks {
  checkExpression: (input: CheckExpressionInput) => Promise<FieldCheck>
  checkTemplate: (input: CheckTemplateInput) => Promise<FieldCheck>
}

export interface CheckExpressionInput {
  source: string
  yamlPath: string
  locals: readonly string[]
}

export interface CheckTemplateInput {
  text: string
  yamlPath: string
  locals: readonly string[]
}

/** `document` reads the working document as it is now (a stable function). */
export function useFieldChecks(document: () => JsonObject): FieldChecks {
  const api = useApi()
  const checkExpression = useCallback(
    ({ source, yamlPath, locals }: CheckExpressionInput) => {
      const check: ExpressionCheck = {
        document: document(),
        source,
        yaml_path: yamlPath,
        local_names: [...locals],
      }

      return unwrap(api.validateExpression(check))
    },
    [api, document],
  )
  const checkTemplate = useCallback(
    ({ text, yamlPath, locals }: CheckTemplateInput) => {
      const check: TemplateCheck = {
        document: document(),
        text,
        yaml_path: yamlPath,
        local_names: [...locals],
      }

      return unwrap(api.validateTemplate(check))
    },
    [api, document],
  )

  return { checkExpression, checkTemplate }
}
