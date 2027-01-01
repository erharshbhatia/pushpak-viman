# Demo script

A guided tour of about ten minutes. It uses Akasha Compute, a fictional GPU cloud with synthetic customers.

## Before you start

1. Set `GOOGLE_API_KEY` in `.env` and run `make stack`.
2. Open <http://127.0.0.1:8088>.
3. Rehearse once: replies come from a live model and vary in wording.

## 1. The problem (1 minute)

> A chatbot that only talks cannot restart a server. An agent that can do anything should not be trusted to. This project separates understanding from authority.

## 2. The workflow (2 minutes)

Open `diagnose_gpu_issue` in the builder. Follow the path: identify the customer, pick an instance, read its state, investigate, offer an action.

Select the `investigate` node and show its goal, its read-only tools, the bound account and its limits.

> The agent investigates. It has no tool that changes anything.

## 3. Diagnosis with an agent (3 minutes)

Open the live web chat as the customer with the hardware fault. Describe a crashing training job in your own words. Then open the run trace and show each tool call, and the evidence ids the agent cited.

> It chose which tools to call. The workflow checked that every piece of evidence is real.

## 4. Consent and a durable wait (2 minutes)

Choose the restart. Show that nothing happens before you confirm. After you confirm, the workflow waits for a signed callback from the data centre.

Restart the worker while it waits: `docker compose restart worker`. The conversation carries on.

## 5. Language (1 minute)

Start again in Hindi or Bengali, including in Latin letters. Ask about cost halfway through and show that the first request is kept.

Open **Conversations** and find the chat you just had. It shows every message, the workflows that ran and how each reply was decided.

## 6. When things go wrong (1 minute)

Pick one:

- Report smoke in the server room. The emergency workflow takes over from whatever was running.
- Ask about another customer's account. The chat goes to a person, and nothing is read or changed.

## Questions to expect

**Why not let the agent run the whole conversation?** Consent, money and safety need rules that can be tested and audited. The agent is used where judgement helps.

**Why ADK?** It provides the agent loop, tool calling and callbacks. The engine adds durability, evidence and business limits around it.

**What if Gemini is unavailable?** Buttons, danger word lists and saved work keep going. The diagnosis falls back to a rule table.
