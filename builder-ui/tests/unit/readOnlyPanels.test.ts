/** The version page's step read-out: the draft column's sections, in plain words, codes folded away. */
import { describe, expect, it } from "vitest"

import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { stepReadOut, type StepReadOut } from "@/pages/view/model/readOut"
import { defined } from "@/shared/lib/defined"
import { asObject } from "@/shared/lib/json"

import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"
import { textAt } from "./support/json"

const vocabulary = vocabularyFrom({ subgraphs: catalogFixture().subgraphs })

/** Everything the panel shows without opening "Show technical details". */
function visibleText(o: StepReadOut): string {
  const parts = [o.kind, o.name, o.summary, ...o.notes, o.reusableFlow?.title ?? ""]

  for (const s of o.settings) parts.push(s.label, s.text ?? "", ...(s.chips ?? []))

  for (const l of [...o.next, ...o.reachedFrom]) parts.push(l.words, l.stepName)

  return parts.join("\n")
}

describe("step read-out (version page)", () => {
  it("keeps the id and the stored node under technical details", () => {
    const spec = graphFixture("diagnose_gpu_issue").spec
    const ids = Object.keys(asObject(spec.nodes))
    const out = defined(
      stepReadOut({ spec, stepId: defined(ids[1], "second step id"), vocabulary }),
      "read-out of the second step",
    )

    expect(out.technical.id).toBe(ids[1])
    expect(out.name).not.toBe("")
    expect(out.technical.stored).toContain('"')
    expect(stepReadOut({ spec, stepId: "no_such_step", vocabulary })).toBeNull()
  })

  it("shows no tool code, versioned ref or formula outside technical details, for every step", () => {
    for (const g of graphFixtures()) {
      for (const [id, raw] of Object.entries(asObject(g.spec.nodes))) {
        const node = asObject(raw)
        const text = visibleText(
          defined(stepReadOut({ spec: g.spec, stepId: id, vocabulary }), `read-out of ${id}`),
        )
        const where = `${g.graph_id}@${g.version}/${id}`

        if (typeof node.tool === "string") expect(text, where).not.toContain(node.tool)

        if (node.type === "SUBGRAPH") expect(text, where).not.toMatch(/[a-z_]+@\d+/)

        expect(text, where).not.toContain(".matches(")
        expect(text, where).not.toMatch(/\bExpects\b|\bAccepts only\b/)
      }
    }
  })

  it("puts an action under its plain title and its code under technical details", () => {
    const found = defined(
      graphFixtures().flatMap((g) =>
        Object.entries(asObject(g.spec.nodes)).flatMap(([id, raw]) => {
          const node = asObject(raw)

          return node.type === "ACT"
            ? [{ spec: g.spec, id, tool: textAt(node.tool, `${id}.tool`) }]
            : []
        }),
      )[0],
      "first stored ACT step",
    )
    const out = defined(
      stepReadOut({ spec: found.spec, stepId: found.id, vocabulary }),
      `read-out of ${found.id}`,
    )

    expect(out.settings.find((s) => s.label === "Action")?.text).toBeTruthy()
    expect(out.technical.stored).toContain(found.tool)
  })

  it("links a reusable-flow step by its title", () => {
    const found = defined(
      graphFixtures().flatMap((g) =>
        Object.entries(asObject(g.spec.nodes))
          .filter(([, raw]) => asObject(raw).type === "SUBGRAPH")
          .map(([id]) => ({ spec: g.spec, id })),
      )[0],
      "first stored SUBGRAPH step",
    )
    const flow = defined(
      defined(
        stepReadOut({ spec: found.spec, stepId: found.id, vocabulary }),
        `read-out of ${found.id}`,
      ).reusableFlow,
      `reusable flow of ${found.id}`,
    )

    expect(flow.title).not.toMatch(/@/)
    expect(flow.version).toBeGreaterThan(0)
  })

  it('lists each wired exit under "what happens next" and again under "reached from" on its target', () => {
    const spec = graphFixture("restart_instance").spec

    for (const id of Object.keys(asObject(spec.nodes))) {
      for (const link of defined(stepReadOut({ spec, stepId: id, vocabulary }), `read-out of ${id}`)
        .next) {
        const back = defined(
          stepReadOut({ spec, stepId: link.stepId, vocabulary }),
          `read-out of ${link.stepId}`,
        ).reachedFrom

        expect(back.some((b) => b.stepId === id && b.words === link.words)).toBe(true)
      }
    }
  })
})
