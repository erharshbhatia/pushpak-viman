/**
 * Graph templates: small, generic starting points for a new graph. Each
 * holds the body of a graph document (nodes, responses, and the context, params, types and
 * policies they need); `buildFromTemplate` adds the header and the kind's own sections. They
 * use only the engine's built-in tools (`engine.*`) or none, and no tenant or workflow words; a
 * template may use a published ready-made flow by what it does (identify the customer), and may
 * leave one action for the author to pick. Every other template validates with `POST /validate`
 * as a ROOT and as a SUBGRAPH (e2e); one with an action to pick reports only that.
 */
import type { JsonObject } from "@/shared/lib/json"

/** A starting point for a new graph: what the author sees and the document body it adds. */
export interface GraphTemplate {
  id: string
  title: string
  description: string
  /**
   * Document sections besides `graph`, `intents`, `defaults` and `interface`. Must have a `done`
   * COMPLETE node.
   */
  body: JsonObject
  /**
   * Ready-made flows it uses when the server has them published
   * (`features/start-workflow/model/build-template.ts`, `withReadyMadeParts`).
   */
  usesParts?: readonly ReadyMadePart[]
}

/** A ready-made flow a template can use in place of its own cards. */
export type ReadyMadePart = "identify"

/**
 * The note on a template's action card the author still has to pick. Picking an action clears
 * it (`editors/nodes/action.tsx`), so it never outlives the choice.
 */
export const ACTION_PLACEHOLDER_NOTE =
  "Pick the action that raises a ticket in your system: it isn't chosen yet."

/**
 * Whether a card's note is a template's "pick your action" note (this one, or the counter
 * stand-in's).
 */
export function isActionPlaceholderNote(note: unknown): boolean {
  return (
    note === ACTION_PLACEHOLDER_NOTE ||
    note === "A stand-in that counts the request: pick your system's action here."
  )
}

const text = (en: string): JsonObject => ({ mode: "TEMPLATE", text: { en: { default: en } } })
const done: JsonObject = { type: "COMPLETE", outcome: "DONE" }

/** The templates the new-workflow page offers, in the order it lists them. */
export const TEMPLATES: readonly GraphTemplate[] = [
  {
    // The shape of most "report something" requests, in the order a business author tells it:
    // identify the customer, ask what is wrong, check before raising, raise a ticket once, share
    // it, ask for feedback. Every card has a name. When the server has a published ready-made
    // flow that identifies the customer (by the mobile they write from), the first card uses it
    // (`withReadyMadeParts`); otherwise the customer types a reference. The ticket card is a real
    // action left for the author to pick ("Raise a ticket"): validation asks for it, and picking
    // it fills its details from what the flow saved (the customer, what they said).
    id: "report_problem",
    title: "Report a problem and raise a ticket",
    description:
      "Identify the customer, ask what is wrong, check before raising, raise a ticket once, share it, and ask for feedback.",
    usesParts: ["identify"],
    body: {
      types: { LinkResult: { fields: { linked: { type: "bool" } } } },
      context: {
        reference: { type: "string", source: "CUSTOMER", pii: true },
        link: { type: "local.LinkResult", source: "ENTERPRISE" },
        // Named so a ticket action's "detail" or "problem" input fills from it by itself.
        problem_detail: { type: "string", source: "CUSTOMER" },
        ticket: { type: "string", source: "ENTERPRISE" },
        rating: { type: "enum[1, 2, 3, 4, 5]", source: "CUSTOMER" },
      },
      entry: "identify_customer",
      nodes: {
        identify_customer: {
          type: "COLLECT",
          title: "Identify the customer",
          prompt: "identify_customer",
          slot: {
            name: "reference",
            type: "string",
            extract: "none",
            validate: "size(value) > 0 && size(value) <= 40",
          },
          accept: ["text"],
          max_attempts: 3,
          prompt_ttl: "24h",
          save_as: "ctx.reference",
          edges: { next: "remember_customer", exhausted: "sorry", timeout: "done" },
        },
        remember_customer: {
          type: "ACT",
          title: "Remember who the customer is",
          tool: "engine.contact.link_customer",
          input: { contact: "conversation.contact.id", customer_ref: "ctx.reference" },
          idempotency_key: "conversation.contact.id + ':' + ctx.reference",
          save_as: "ctx.link",
          edges: { confirmed: "ask_problem", failed: "ask_problem", unknown: "ask_problem" },
        },
        ask_problem: {
          type: "COLLECT",
          title: "Ask what is wrong",
          prompt: "ask_problem",
          slot: {
            name: "problem_detail",
            type: "string",
            extract: "none",
            validate: "size(value) > 0",
          },
          accept: ["text"],
          max_attempts: 2,
          prompt_ttl: "24h",
          save_as: "ctx.problem_detail",
          edges: { next: "confirm_ticket", exhausted: "sorry", timeout: "done" },
        },
        confirm_ticket: {
          type: "CONFIRM",
          title: "Check before raising",
          prompt: "confirm_ticket",
          prompt_ttl: "24h",
          edges: { yes: "open_ticket", no: "reply_cancelled", timeout: "done" },
        },
        open_ticket: {
          type: "ACT",
          title: "Raise a ticket",
          description: ACTION_PLACEHOLDER_NOTE,
          input: {},
          requires_confirmation: true,
          save_as: "ctx.ticket",
          edges: { confirmed: "tell_ticket", failed: "sorry", unknown: "reply_checking" },
        },
        tell_ticket: {
          type: "INFORM",
          title: "Tell the customer the ticket is raised",
          message: "tell_ticket",
          edges: { next: "ask_rating" },
        },
        ask_rating: {
          type: "CHOOSE",
          title: "Ask for feedback",
          prompt: "ask_rating",
          choices: ["1", "2", "3", "4", "5"],
          choice_labels: "rating_label",
          prompt_ttl: "24h",
          save_as: "ctx.rating",
          edges: { next: "thanks", timeout: "done" },
        },
        thanks: {
          type: "INFORM",
          title: "Say thank you",
          message: "thanks",
          edges: { next: "done" },
        },
        reply_checking: {
          type: "RESPOND",
          title: "Say we are checking",
          message: "reply_checking",
          edges: { next: "done" },
        },
        reply_cancelled: {
          type: "RESPOND",
          title: "Say nothing was raised",
          message: "reply_cancelled",
          edges: { next: "done" },
        },
        sorry: { type: "RESPOND", title: "Say sorry", message: "sorry", edges: { next: "done" } },
        done: { ...done, title: "Done" },
      },
      responses: {
        identify_customer: text("To help you, please type your customer reference."),
        ask_problem: text("Thanks. Please tell us what's wrong."),
        confirm_ticket: text(
          'Shall we raise a ticket for this problem: "{{ ctx.problem_detail }}"?',
        ),
        tell_ticket: text("We have raised a ticket for you. We will keep you updated here."),
        ask_rating: text("How easy was this, from 1 (hard) to 5 (very easy)?"),
        rating_label: text(
          "{{ {'1': '1 - Hard', '2': '2', '3': '3', '4': '4', '5': '5 - Very easy'}[item] }}",
        ),
        thanks: text("Thank you for your feedback."),
        reply_checking: text(
          "We are checking whether your ticket went through and will update you here.",
        ),
        reply_cancelled: text("Okay, we have not raised a ticket."),
        sorry: text("Sorry, we could not raise a ticket right now. Please try again later."),
      },
    },
  },
  {
    id: "yes_no",
    title: "Yes/no question → two replies",
    description: "Ask a yes/no question and reply differently to each answer.",
    body: {
      context: {},
      entry: "ask",
      nodes: {
        ask: {
          type: "CONFIRM",
          prompt: "ask",
          prompt_ttl: "24h",
          edges: { yes: "reply_yes", no: "reply_no", timeout: "done" },
        },
        reply_yes: { type: "RESPOND", message: "reply_yes", edges: { next: "done" } },
        reply_no: { type: "RESPOND", message: "reply_no", edges: { next: "done" } },
        done,
      },
      responses: {
        ask: text("Would you like us to go ahead?"),
        reply_yes: text("Great, we will go ahead."),
        reply_no: text("No problem, we will leave it for now."),
      },
    },
  },
  {
    id: "ask_lookup_reply",
    title: "Ask for information → look up → reply",
    description: "Ask the customer for a reference, look it up, and reply with what was found.",
    body: {
      context: {
        reference: { type: "string", source: "CUSTOMER" },
        record: { type: "engine.Counter", source: "ENTERPRISE" },
      },
      entry: "ask_reference",
      nodes: {
        ask_reference: {
          type: "COLLECT",
          prompt: "ask_reference",
          slot: {
            name: "reference",
            type: "string",
            extract: "none",
            validate: "size(value) > 0 && size(value) <= 40",
          },
          accept: ["text"],
          max_attempts: 2,
          prompt_ttl: "24h",
          save_as: "ctx.reference",
          edges: { next: "look_up", exhausted: "sorry", timeout: "done" },
        },
        look_up: {
          type: "FETCH",
          calls: {
            record: {
              tool: "engine.counter.get",
              input: { namespace: "'requests'", subject: "ctx.reference" },
              save_as: "ctx.record",
            },
          },
          edges: { next: "reply", error: "sorry" },
        },
        reply: { type: "RESPOND", message: "reply", edges: { next: "done" } },
        sorry: { type: "RESPOND", message: "sorry", edges: { next: "done" } },
        done,
      },
      responses: {
        ask_reference: text("Please type your reference number."),
        reply: text("We found {{ ctx.record.count }} earlier requests for {{ ctx.reference }}."),
        sorry: text("Sorry, we could not look that up right now. Please try again later."),
      },
    },
  },
  {
    id: "lookup_decide_act",
    title: "Look up → decide by rules → act → confirm",
    description:
      "Look up a count, apply a rules table, ask before acting, act once, and confirm the result.",
    body: {
      params: { max_requests: 3, window: "30d" },
      types: { Decision: { fields: { allowed: { type: "bool" } } } },
      context: {
        record: { type: "engine.Counter", source: "ENTERPRISE" },
        decision: { type: "local.Decision", source: "COMPUTED" },
      },
      entry: "look_up",
      nodes: {
        look_up: {
          type: "FETCH",
          calls: {
            record: {
              tool: "engine.counter.get",
              input: { namespace: "'requests'", subject: "'traversal:' + traversal.id" },
              save_as: "ctx.record",
            },
          },
          edges: { next: "decide", error: "sorry" },
        },
        decide: {
          type: "DECIDE",
          policy: "request_limit",
          save_as: "ctx.decision",
          edges: {
            next: [{ when: "ctx.decision.allowed", to: "ask_go_ahead" }, { to: "tell_limit" }],
            unknown: "sorry",
          },
        },
        ask_go_ahead: {
          type: "CONFIRM",
          prompt: "ask_go_ahead",
          prompt_ttl: "24h",
          edges: { yes: "act", no: "reply_cancelled", timeout: "done" },
        },
        act: {
          type: "ACT",
          tool: "engine.counter.increment",
          input: {
            namespace: "'requests'",
            subject: "'traversal:' + traversal.id",
            event_ref: "traversal.id",
            window: "duration(params.window)",
          },
          idempotency_key: "'request:' + traversal.id",
          requires_confirmation: true,
          save_as: "ctx.record",
          edges: { confirmed: "reply_done", failed: "sorry", unknown: "reply_checking" },
        },
        reply_done: { type: "RESPOND", message: "reply_done", edges: { next: "done" } },
        reply_checking: { type: "RESPOND", message: "reply_checking", edges: { next: "done" } },
        reply_cancelled: { type: "RESPOND", message: "reply_cancelled", edges: { next: "done" } },
        tell_limit: { type: "RESPOND", message: "tell_limit", edges: { next: "done" } },
        sorry: { type: "RESPOND", message: "sorry", edges: { next: "done" } },
        done,
      },
      policies: {
        request_limit: {
          output: { allowed: { type: "bool" } },
          rules: [
            {
              id: "R1_UNDER_LIMIT",
              when: "ctx.record.count < params.max_requests",
              then: { allowed: true },
            },
            { id: "R2_AT_LIMIT", when: "true", then: { allowed: false } },
          ],
          on_unknown: { allowed: false },
        },
      },
      responses: {
        ask_go_ahead: text("Shall we go ahead with your request?"),
        reply_done: text("Done: your request is recorded."),
        reply_checking: text(
          "We are checking whether your request went through and will update you here.",
        ),
        reply_cancelled: text("Okay, we have not made any change."),
        tell_limit: text("You have reached the limit for this request. Please try again later."),
        sorry: text("Sorry, we could not do that right now. Please try again later."),
      },
    },
  },
  {
    id: "feedback",
    title: "Collect feedback (rating 1–5)",
    description: "Ask for a rating from 1 to 5 and thank the customer.",
    body: {
      context: { rating: { type: "enum[1, 2, 3, 4, 5]", source: "CUSTOMER" } },
      entry: "ask_rating",
      nodes: {
        ask_rating: {
          type: "CHOOSE",
          prompt: "ask_rating",
          choices: ["1", "2", "3", "4", "5"],
          choice_labels: "rating_label",
          prompt_ttl: "24h",
          save_as: "ctx.rating",
          edges: { next: "thanks", timeout: "done" },
        },
        thanks: { type: "INFORM", message: "thanks", edges: { next: "done" } },
        done,
      },
      responses: {
        ask_rating: text(
          "How would you rate your experience today, from 1 (poor) to 5 (excellent)?",
        ),
        rating_label: text(
          "{{ {'1': '1 - Poor', '2': '2', '3': '3', '4': '4', '5': '5 - Excellent'}[item] }}",
        ),
        thanks: text("Thank you for your feedback."),
      },
    },
  },
  {
    id: "handoff",
    title: "Hand to a person",
    description: "Offer to connect the customer to a person, then hand the conversation over.",
    body: {
      context: {},
      entry: "offer",
      nodes: {
        offer: {
          type: "CONFIRM",
          prompt: "offer",
          prompt_ttl: "24h",
          edges: { yes: "hand_over", no: "reply_no", timeout: "done" },
        },
        hand_over: {
          type: "HANDOFF",
          queue: "customer_support",
          reason_codes: "['CUSTOMER_REQUEST']",
          summary: "handoff_summary",
          customer_message: "handoff_customer",
          sla: "15m",
          edges: { release: "done", sla_breach: "sla_apology" },
        },
        sla_apology: { type: "INFORM", message: "sla_apology", edges: { next: "done" } },
        reply_no: { type: "RESPOND", message: "reply_no", edges: { next: "done" } },
        done,
      },
      responses: {
        offer: text("Would you like to talk to a person?"),
        handoff_customer: text(
          "We are connecting you to our support team. Someone will reply here shortly.",
        ),
        handoff_summary: text("The customer asked to talk to a person."),
        sla_apology: text("Sorry for the wait. Our team is still on it and will reply here."),
        reply_no: text("Sure. Tell me what you need and I will help."),
      },
    },
  },
]

export function templateById(id: string): GraphTemplate | undefined {
  return TEMPLATES.find((t) => t.id === id)
}
