# `src/conditions`: the condition builder

Conditions are built as rows of **[field] [operator] [value]**; anything the builder can't express shows read-only as a **custom expression** with "Edit as expression"; stored graphs open in the builder wherever their conditions parse.

Pure TypeScript except `ConditionBuilder.tsx` and `FieldPicker.tsx`. It knows nothing about nodes, edges or policies: callers pass the stored text, the data scope, a checker and an expression editor. Import from `src/conditions` (the `index.ts`).

## The subset

| Builder row                                                          | CEL it reads and writes                                                                                                                                    |
| -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| is / is not / is more than / is at least / is less than / is at most | `field == x`, `!=`, `>`, `>=`, `<`, `<=`; `x` is a literal, a parameter (`params.y`) or another field                                                      |
| is one of / is not one of                                            | `field in ['A', 'B']`, `!(field in [...])`                                                                                                                 |
| is in the list / is not in the list                                  | `field in ctx.list`, `!(field in ctx.list)`                                                                                                                |
| exists / does not exist                                              | `has(field)`, `!has(field)`                                                                                                                                |
| is yes / is no                                                       | `field`, `!field` (a yes/no field read as is)                                                                                                              |
| is not empty / is empty / has (more than, at least, …) N items       | `size(field) > 0`, `size(field) == 0`, `size(field) op N` (`count(field)` is read and kept too)                                                            |
| has an item where / has no item where / has only items where         | `list.exists(i, …)`, `!list.exists(i, …)`, `list.all(i, …)`; the rows under it are a nested builder whose fields are the item's (`i.status`, "its status") |
| matches the pattern / does not match                                 | `text.matches('^[0-9]{10}$')`, `!text.matches(…)`; `patterns.ts` names the common patterns (mobile, email, digits, PIN/postcode, id, year-month, date)     |
| is within …% of / is not within                                      | the engine's `within(a, b, pct)` (graph-format §5.3): `abs(a - b) <= abs(b) * pct / 100`; `b` a number or field, `pct` a number or parameter               |
| is less than / at most / more than / at least … ago                  | `now op field + d`                                                                                                                                         |
| is less than / at most / more than / at least … from now             | `field op now + d`                                                                                                                                         |
| and / or groups, "not"                                               | `&&`, `\|\|` (nested groups in parentheses), `!( … )`                                                                                                      |

A duration `d` is `duration('15m')`, `duration(params.x)` (a parameter written like `15m`) or `duration(string(params.x) + 'm')` (a number parameter in a unit). The dropdown offers the `<` and `>=` time offsets; `<=` and `>` are read and kept.

Anything else (other methods and macros such as `.exists_one()`, other functions, other arithmetic, ternaries, indexes, a bare literal such as `true`, `null`) is a custom expression: `parseCondition` returns `{ ok: false, reason }` and the text is never rewritten.

`parse.ts` reads CEL into a general expression tree (`parseCel`: ternaries, `+`, indexes, selections, calls and methods) and `toCondition` maps the subset onto rules; the value helpers in `src/values` (`helpers.ts`, `template.ts`) read the same tree.

Printing is deterministic (single-quoted strings, one space around operators, nested groups in parentheses), so printing a parsed condition gives back `x` for text written that way. Over the 12 stored graphs, 64 of 71 conditions parse (edge `when`, BRANCH `switch`, policy `when`); the other 7 are policy rows whose `when` is `true`, shown as the policy's "Otherwise" row. See `tests/unit/conditions.test.ts`.

Literals follow the field's type (from `graph/dataScope.ts`): `enum[...]` values (slot types, and fields of catalog and local types) are a dropdown and print quoted; `bool` is yes/no (`true`/`false`); `int`/`decimal` are numbers; text is auto-quoted. A field with no declared type keeps the kind its value already has.

Inside "has an item where", the fields offered are the item itself, the item's fields (found through any scope entry of the item's type: `itemFields`), the ones the condition already reads, then everything outside; "another field of the item…" names one the type doesn't list.

## API

```ts
import {
  parseCondition,
  printCondition, // text ⇄ model (Parsed = {ok, condition} | {ok: false, reason})
  parseCel,
  conditionOf, // text → expression tree → model (the value helpers use the tree too)
  PATTERN_PRESETS,
  patternPreset, // the named regular expressions of "matches the pattern"
  itemFields, // the scope inside "has an item where"
  parseFieldPath, // a plain field path, e.g. a BRANCH switch, or null
  describeCondition, // plain English: "the operation status is DONE and tries is more than 2"
  operatorsFor,
  typeKind,
  enumValues,
  fixedValues,
  literalFor,
  fieldLabel,
} from "../conditions"
import { ConditionBuilder, type ConditionBuilderProps } from "./ConditionBuilder" // the component
import { FieldPicker } from "./FieldPicker" // the grouped field select the builder uses
```

`<ConditionBuilder>` props:

| Prop                                    | Meaning                                                                                                                                                                                                                                                       |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `value: string`                         | The stored CEL text; `''` is "no condition".                                                                                                                                                                                                                  |
| `onChange(text)`                        | Called with the rows printed as CEL once every row is complete (`''` once no row is left). While a row is unfinished nothing is written, so a half-edited condition never replaces the stored one.                                                            |
| `fields: ScopeEntry[]`                  | What the condition may read: `dataScope(spec, catalogTypes, locals)`.                                                                                                                                                                                         |
| `renderExpression({ value, onChange })` | The expression editor "Edit as expression" opens (node editors pass `CelInput`).                                                                                                                                                                              |
| `check?(text)`                          | The live check of the printed text (`POST /validate/expression`); omitted: no check line.                                                                                                                                                                     |
| `testId`                                | Base of every data-testid: `<id>-rule-<pos>-field` / `-op` / `-source` / `-value` / `-remove`, `<id>-and`, `<id>-or`, `<id>-join-<group>-<i>`, `<id>-preview`, `<id>-edit-expression`, `<id>-use-builder`, `<id>-custom`, `<id>-add-first`, and `check-<id>`. |
| `optional?`                             | Empty means "always" (a guard): starts with "+ add a condition" instead of an empty row.                                                                                                                                                                      |
| `emptyText?`, `lead?`                   | The empty-state text ("Always runs.") and the preview's first word ("when", "if").                                                                                                                                                                            |

The component re-reads `value` when it changes from outside (undo, a node switch) and keeps its own rows otherwise.

## Using it

- Node editors: `src/editors/edges/ConditionField.tsx` wires it to the editor environment (data scope of the working document, `env.checkExpression`, `CelInput`). Used by the BRANCH routes, guarded branches on any edge label, and the guard ("Run this node only if…").
- Policy `when` cells: build `fields` with `dataScope(document, namedTypes)`, pass a `check` that calls `api.validateExpression({ source, document, yaml_path })` for the cell's `yaml_path`, and the settings expression input as `renderExpression`. A rule whose `when` is `true` is the policy's "otherwise" and is not in the subset: show it as the Otherwise row rather than through the builder.
