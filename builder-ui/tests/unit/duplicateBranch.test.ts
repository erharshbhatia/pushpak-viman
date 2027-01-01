/**
 * "Duplicate this branch": which nodes a branch holds (stop at shared nodes and endings used
 * elsewhere), unique ids, "(copy)" names, kept settings, exits between copies and to shared
 * targets, and the copy placed beside the original without covering anything.
 */
import { describe, expect, it } from "vitest"

import { outgoingOf, flowPositions, type FlowCopy } from "@/entities/flow/model/flow-edits"
import {
  branchOf,
  branchOffset,
  duplicateBranch,
  type Box,
} from "@/features/flow-canvas/model/duplicate-branch"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject } from "@/shared/lib/json"

import { objectAt, objectsAt } from "./support/json"

/**
 * ask --yes--> why_a --> say_a --> done        (branch A: why_a, say_a, then the shared ending)
 *     --no---> why_b --> say_b --> done
 *                    \-> shared_note <-- say_b (shared_note has two ways in: stays out)
 *     --other--> side --> shared_note
 */
function flow(): FlowCopy {
  return {
    spec: {
      graph: { id: "g", version: 1, kind: "ROOT" },
      entry: "ask",
      nodes: {
        ask: { type: "CONFIRM", prompt: "q", edges: { yes: "why_a", no: "why_b", other: "side" } },
        why_a: {
          type: "RESPOND",
          title: "Refuse: reason A",
          message: "m_a",
          edges: { next: "say_a" },
        },
        say_a: { type: "RESPOND", message: "m_a2", edges: { next: "conversation_ended" } },
        why_b: {
          type: "RESPOND",
          title: "Refuse: reason B",
          message: "m_b",
          edges: { next: "say_b" },
        },
        say_b: { type: "RESPOND", message: "m_b2", edges: { next: "shared_note" } },
        side: { type: "RESPOND", message: "m_s", edges: { next: "shared_note" } },
        shared_note: { type: "RESPOND", message: "m_n", edges: { next: "conversation_ended" } },
        conversation_ended: { type: "COMPLETE", outcome: "CONVERSATION_ENDED" },
      },
      responses: {},
    },
    layout: null,
  }
}

const names = (id: string) => `Step ${id}`

describe("what a branch holds", () => {
  it("is the node and what only it leads to; shared nodes and the shared ending stay out", () => {
    expect(branchOf(flow().spec, "why_a")).toEqual(["why_a", "say_a"])
    expect(branchOf(flow().spec, "why_b")).toEqual(["why_b", "say_b"])
  })

  it("a node something else also leads to is not copied, nor what only it leads to", () => {
    const copy = flow()
    // side leads on to why_a too, so why_a (and say_a, only reached through it) is shared: ask also leads to it
    const nodes = {
      ...asObject(copy.spec.nodes),
      side: { type: "RESPOND", message: "x", edges: { next: "why_a" } },
    }
    const spec = { ...copy.spec, nodes }

    expect(branchOf(spec, "side")).toEqual(["side"])
    // from the node that leads to every one of them, they are all inside
    expect(branchOf(spec, "ask")).toEqual([
      "ask",
      "why_a",
      "say_a",
      "why_b",
      "say_b",
      "side",
      "shared_note",
    ])
  })

  it("never takes the start, and a branch that loops back to its root copies the loop", () => {
    const copy = flow()
    const looped = {
      ...copy.spec,
      nodes: {
        ...asObject(copy.spec.nodes),
        say_a: { type: "RESPOND", message: "m", edges: { next: "why_a" } },
      },
    }

    expect(branchOf(looped, "why_a")).toEqual(["why_a", "say_a"])
    const back = {
      ...copy.spec,
      nodes: {
        ...asObject(copy.spec.nodes),
        say_a: { type: "RESPOND", message: "m", edges: { next: "ask" } },
      },
    }

    expect(branchOf(back, "why_a")).toEqual(["why_a", "say_a"])
  })

  it("is empty for a node that does not exist", () => {
    expect(branchOf(flow().spec, "nope")).toEqual([])
  })
})

describe("copying a branch", () => {
  it('gives every copy a new unique id and "(copy)" name, and keeps settings', () => {
    const before = flow()
    const made = defined(
      duplicateBranch({
        source: before,
        rootId: "why_a",
        nameOf: names,
        boxes: new Map(),
      }),
      "copy of branch why_a",
    )
    const nodes = asObject(made.copy.spec.nodes)

    expect(Object.keys(nodes)).toHaveLength(Object.keys(asObject(before.spec.nodes)).length + 2)
    expect(new Set(Object.keys(nodes)).size).toBe(Object.keys(nodes).length)
    const root = asObject(nodes[made.root])

    expect(root.title).toBe("Refuse: reason A (copy)")
    expect(root.message).toBe("m_a")
    const tail = asObject(nodes[defined(made.ids.get("say_a"), "copied id of say_a")])

    expect(tail.title).toBe("Step say_a (copy)")
    expect(tail.message).toBe("m_a2")
    expect(made.ids.get("why_a")).toBe(made.root)
    expect(
      Object.values([...made.ids.values()]).every((id) => !(id in asObject(before.spec.nodes))),
    ).toBe(true)
  })

  it("connects copies to each other and to the same shared targets; the original is untouched", () => {
    const before = flow()
    const snapshot = canonical(before.spec)
    const made = defined(
      duplicateBranch({
        source: before,
        rootId: "why_b",
        nameOf: names,
        boxes: new Map(),
      }),
      "copy of branch why_b",
    )
    const tail = defined(made.ids.get("say_b"), "copied id of say_b")

    expect(outgoingOf(made.copy.spec, made.root)[0]?.targets[0]?.to).toBe(tail)
    expect(outgoingOf(made.copy.spec, tail)[0]?.targets[0]?.to).toBe("shared_note")
    expect(canonical(before.spec)).toBe(snapshot)
    // nothing leads to the copy yet, and the original's exits are unchanged
    expect(outgoingOf(made.copy.spec, "ask").flatMap((g) => g.targets.map((t) => t.to))).toEqual([
      "why_a",
      "why_b",
      "side",
    ])
  })

  it('a second copy gets "(copy 2)" and fresh ids', () => {
    const first = defined(
      duplicateBranch({
        source: flow(),
        rootId: "why_a",
        nameOf: names,
        boxes: new Map(),
      }),
      "copy of branch why_a",
    )
    const second = defined(
      duplicateBranch({
        source: first.copy,
        rootId: "why_a",
        nameOf: names,
        boxes: new Map(),
      }),
      "copy of branch why_a",
    )

    expect(asObject(asObject(second.copy.spec.nodes)[second.root]).title).toBe(
      "Refuse: reason A (copy 2)",
    )
    expect(second.root).not.toBe(first.root)
  })

  it("keeps conditions on list exits", () => {
    const copy = flow()
    const nodes: JsonObject = {
      ...asObject(copy.spec.nodes),
      why_a: {
        type: "BRANCH",
        title: "Split",
        edges: {
          next: [
            { to: "say_a", when: "ctx.x", note: "kept" },
            { to: "shared_note", when: null },
          ],
        },
      },
    }
    const made = defined(
      duplicateBranch({
        source: { ...copy, spec: { ...copy.spec, nodes } },
        rootId: "why_a",
        nameOf: names,
        boxes: new Map(),
      }),
      "copy of branch why_a",
    )
    const exits = objectsAt(
      objectAt(asObject(asObject(made.copy.spec.nodes)[made.root]).edges, "edges").next,
      "edges.next",
    )

    expect(exits[0]).toEqual({ note: "kept", when: "ctx.x", to: made.ids.get("say_a") })
    expect(exits[1]).toEqual({ when: null, to: "shared_note" })
  })

  it("is null for a node that does not exist", () => {
    expect(
      duplicateBranch({ source: flow(), rootId: "nope", nameOf: names, boxes: new Map() }),
    ).toBeNull()
  })
})

const box = (x: number, y: number): Box => ({ x, y, w: 100, h: 60 })

describe("placing the copy", () => {
  it("moves the whole branch by one offset to the right when that is free", () => {
    const boxes = new Map([
      ["ask", box(0, 0)],
      ["why_a", box(0, 200)],
      ["say_a", box(0, 300)],
    ])
    const made = defined(
      duplicateBranch({ source: flow(), rootId: "why_a", nameOf: names, boxes }),
      "copy of branch why_a",
    )
    const at = flowPositions(made.copy.layout)

    expect(at.get(made.root)).toEqual({ x: 148, y: 200 })
    expect(at.get(defined(made.ids.get("say_a"), "copied id of say_a"))).toEqual({ x: 148, y: 300 })
  })

  it("goes below when the right is taken, and never covers another node", () => {
    const boxes = new Map([
      ["why_a", box(0, 200)],
      ["say_a", box(0, 300)],
      ["why_b", box(148, 200)],
      ["say_b", box(148, 300)],
    ])
    const made = defined(
      duplicateBranch({ source: flow(), rootId: "why_a", nameOf: names, boxes }),
      "copy of branch why_a",
    )
    const at = flowPositions(made.copy.layout)
    const placed = [made.root, defined(made.ids.get("say_a"), "copied id of say_a")].map((id) => {
      const { x, y } = defined(at.get(id), `position of ${id}`)

      return { x, y, w: 100, h: 60 }
    })

    for (const p of placed) {
      for (const other of [
        defined(boxes.get("why_b"), "box why_b"),
        defined(boxes.get("say_b"), "box say_b"),
      ]) {
        const apart =
          p.x + p.w <= other.x ||
          other.x + other.w <= p.x ||
          p.y + p.h <= other.y ||
          other.y + other.h <= p.y

        expect(apart).toBe(true)
      }
    }

    expect(at.get(made.root)).toEqual({ x: 0, y: 408 })
  })

  it("branchOffset is zero for an empty branch", () => {
    expect(branchOffset({ branch: [], others: [box(0, 0)] })).toEqual({ x: 0, y: 0 })
  })

  it("leaves the layout alone when nothing is drawn", () => {
    expect(
      defined(
        duplicateBranch({ source: flow(), rootId: "why_a", nameOf: names, boxes: new Map() }),
        "copy of branch why_a",
      ).copy.layout,
    ).toBeNull()
  })
})
