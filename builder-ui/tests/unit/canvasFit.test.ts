/**
 * Undo folds the canvas's own follow-ups into the author's step; far-away names fit their card;
 * split cards and conditions in the fields' words; a step's saved value and duplicate key follow
 * its name; little words stay little.
 */
import { describe, expect, it } from "vitest"

import { humanise } from "@/entities/flow/model/plain-words"
import { NO_VOCABULARY, skipText, storyDoc, storyOf } from "@/entities/flow/model/story"
import { followName } from "@/pages/draft/model/editors/autofill/follow-name"
import { autoSlotName, withSaveTarget } from "@/pages/draft/model/editors/autofill/save-slot"
import { amend, canRedo, record, redo, startHistory, undo } from "@/pages/draft/model/history"
import {
  defaultKey,
  isAutomaticKey,
  keyName,
  renamedKey,
} from "@/pages/draft/model/values/idempotency"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { objectAt } from "./support/json"

describe("undo: the canvas’s own follow-up is part of the author’s step", () => {
  it("amend replaces the current state without a new step and keeps redo", () => {
    let h = startHistory({ key: "a", state: "A" })

    h = record({ history: h, key: "moved", state: "MOVED" })
    // The canvas then moved a neighbour aside by itself.
    h = amend({ history: h, key: "moved+nudged", state: "MOVED+NUDGED" })
    expect(h.past.map((p) => p.key)).toEqual(["a", "moved+nudged"])
    const back = defined(undo(h), "undo result")

    expect(back.state).toBe("A")
    expect(canRedo(back.history)).toBe(true)
    // A follow-up after the undo (the same nudge again) keeps the redo branch.
    const amended = amend({ history: back.history, key: "a+nudged", state: "A+NUDGED" })

    expect(canRedo(amended)).toBe(true)
    expect(defined(redo(amended), "redo result").state).toBe("MOVED+NUDGED")
  })

  it("amend with the current key changes nothing; on an empty history it starts one", () => {
    const h = startHistory({ key: "a", state: "A" })

    expect(amend({ history: h, key: "a", state: "A2" })).toBe(h)
    expect(
      amend({ history: { past: [], future: [], limit: 5 }, key: "b", state: "B" }).past,
    ).toEqual([{ key: "b", state: "B" }])
  })
})

describe("cards in the fields’ words", () => {
  const spec: JsonObject = {
    context: {
      get_the_ecc_case: { type: "local.EccCase", source: "ENTERPRISE" },
      opted_in: { type: "bool", source: "CUSTOMER" },
      update: { type: "local.Update", source: "ENTERPRISE" },
    },
    types: {
      EccCase: { fields: { stage: { type: "enum[DRAINED,ASSESSED]" } } },
      Update: { fields: { tracking_link: { type: "string" } } },
    },
    nodes: {},
  }
  const doc = storyDoc(spec, NO_VOCABULARY)
  const why = (reason: string) =>
    storyOf({
      node: { id: "lost", type: "FAIL", config: { reason } },
      doc,
      vocabulary: NO_VOCABULARY,
    }).lines.map((l) => l.text)

  it("a split by a field is called after the field, with its own badge", () => {
    const story = storyOf({
      node: { id: "ecc_stage", type: "BRANCH", config: { switch: "ctx.get_the_ecc_case.stage" } },
      doc,
      vocabulary: NO_VOCABULARY,
    })

    expect(story.title).toBe("Split by ECC case › Stage")
    expect(story.kind).toBe("Split")
    expect(story.lines).toEqual([])
    const named = storyOf({
      node: {
        id: "ecc_stage",
        type: "BRANCH",
        config: { switch: "ctx.get_the_ecc_case.stage", title: "ECC stage" },
      },
      doc,
      vocabulary: NO_VOCABULARY,
    })

    expect(named.title).toBe("ECC stage")
    expect(named.lines).toEqual([{ kind: "decide", text: "Split by ECC case › Stage" }])
  })

  it("an ending with a problem says why in words, never the formula", () => {
    expect(why("'Status lost'")).toEqual(["Why: Status lost"])
    expect(why("ctx.update.tracking_link")).toEqual(["Why: Update › Tracking link"])
    expect(why("'Stage: ' + ctx.get_the_ecc_case.stage")).toEqual([
      "Why: worked out when it happens",
    ])
    expect(why("")).toEqual([])
  })

  it('the "run only if" way out reads forwards', () => {
    expect(skipText("has(ctx.update.tracking_link)", doc.fields)).toBe(
      "If Update › Tracking link does not exist",
    )
    expect(skipText("ctx.opted_in", doc.fields)).toBe("If Opted in is no")
    expect(skipText("ctx.get_the_ecc_case.stage == 'ASSESSED'", doc.fields)).toBe(
      "If ECC case › Stage is not “Assessed”",
    )
    expect(skipText("ctx.opted_in && has(ctx.update.tracking_link)", doc.fields)).toMatch(
      /^If this does not hold: Opted in is yes and Update › Tracking link exists$/,
    )
    expect(skipText("", doc.fields)).toBeNull()
  })
})

const stepSpec = (extra: JsonObject = {}): JsonObject => ({
  context: { do_an_action_in_a_system: { type: "gpucloud.RepairTicket", source: "ENTERPRISE" } },
  // A step dropped from the palette is labelled after it until it is saved (its id comes from its name).
  nodes: {
    "Do an action in a system": { type: "ACT", save_as: "ctx.do_an_action_in_a_system" },
    ...extra,
  },
})

describe("derived names follow the step name", () => {
  const config: JsonObject = {
    tool: "crm.create_repair_ticket",
    save_as: "ctx.do_an_action_in_a_system",
    idempotency_key: "'Do an action in a system:' + ctx.account_id + ':' + traversal.id",
  }

  it("renaming moves the saved value and the key onto the new name", () => {
    const out = followName({
      nodeId: "Do an action in a system",
      config,
      spec: stepSpec(),
      from: "",
      to: "Raise ticket",
    })

    expect(out.config.save_as).toBe("ctx.raise_ticket")
    expect(out.config.idempotency_key).toBe("'raise_ticket:' + ctx.account_id + ':' + traversal.id")
    expect(Object.keys(objectAt(out.spec.context, "spec.context"))).toEqual(["raise_ticket"])
    // And again, letter by letter.
    const again = followName({
      nodeId: "Do an action in a system",
      config: out.config,
      spec: out.spec,
      from: "Raise ticket",
      to: "Raise the ticket",
    })

    expect(again.config.save_as).toBe("ctx.raise_the_ticket")
    expect(again.config.idempotency_key).toBe(
      "'raise_the_ticket:' + ctx.account_id + ':' + traversal.id",
    )
  })

  it("a value other steps already read keeps its name; a hand-made one is never touched", () => {
    const read = stepSpec({
      tell: { type: "INFORM", when: "has(ctx.do_an_action_in_a_system.ticket_no)" },
    })
    const kept = followName({
      nodeId: "Do an action in a system",
      config,
      spec: read,
      from: "",
      to: "Raise ticket",
    })

    expect(kept.config.save_as).toBe("ctx.do_an_action_in_a_system")
    expect(kept.spec).toBe(read)
    const own = { ...config, save_as: "ctx.my_ticket", idempotency_key: "ctx.account_id" }
    const untouched = followName({
      nodeId: "x",
      config: own,
      spec: stepSpec(),
      from: "x",
      to: "Raise ticket",
    })

    expect(untouched.config).toBe(own)
  })

  it("a step named before it saves anything saves under its name", () => {
    const named = withSaveTarget({
      nodeId: "act_1",
      nodeType: "ACT",
      config: { tool: "crm.create_repair_ticket", title: "Raise ticket" },
      spec: {},
    })

    expect(named.save_as).toBe("ctx.raise_ticket")
    expect(autoSlotName({ nodeId: "act_1", spec: {}, suffix: "", name: "  " })).toBe("act_1")
  })

  it("the automatic key is written under an id, and older keys made under words still count as automatic", () => {
    const inputs = [{ name: "account_id", type: "string", required: true }]
    const values = { account_id: "ctx.account_id" }

    expect(defaultKey({ name: "Do an action in a system", inputs, values })).toBe(
      "'do_an_action_in_a_system:' + ctx.account_id + ':' + traversal.id",
    )
    expect(
      isAutomaticKey({
        source: "'Do an action in a system:' + ctx.account_id + ':' + traversal.id",
        inputs,
        values,
      }),
    ).toBe(true)
    expect(renamedKey({ source: "'old:' + traversal.id", name: "Raise ticket" })).toBe(
      "'raise_ticket:' + traversal.id",
    )
    expect(renamedKey({ source: "ctx.account_id", name: "Raise ticket" })).toBe("ctx.account_id")
    expect(keyName({ title: "Raise ticket" }, "act_1")).toBe("Raise ticket")
    expect(keyName({ title: " " }, "act_1")).toBe("act_1")
  })

  it("little words stay little in names", () => {
    expect(humanise("check_if_ticket_can_be_raised")).toBe("Check if ticket can be raised")
    expect(humanise("do_an_action_in_a_system")).toBe("Do an action in a system")
    expect(humanise("get_the_ecc_case")).toBe("Get the ECC case")
    expect(humanise("account_id")).toBe("Account ID")
  })
})
