# Eval fixture graphs

Small tenant-neutral graphs the orchestrator evals (`rengine sim eval`) run on. A case may load several sets joined by `+` (`graphs: base+sequencing`), always with `common/`.
They exist to put a conversation into a known state; they are not workflows to measure.

| Set | Loaded for | Graphs |
| --- | --- | --- |
| `common/` | every case | `ev_alarm` (the emergency graph), `ev_person` (the handoff graph), `ev_hours` (ends at once), `ev_owned` (set-up only: a button that puts the chat in a person's hands) |
| `base/` | cases with `graphs: base` | `ev_pay` (choice, then a confirmation that gates a payment), `ev_book`, `ev_status` (free-text reference and a read), `ev_doc` (always ends failed), `ev_summary` (repeated reads in one turn) |
| `declared/` | cases with `graphs: declared` | Graphs that declare what they accept, offer and skip (`accepts`, `offers`, `when_known`, `defaults.on_human_request`) |
| `sequencing/` | cases with `graphs: base+sequencing` | `ev_balance` (asks an 8-digit account, reads, answers), `ev_register` (asks the same account, looks it up, then a confirmation that gates the `evalfx.register_service` write; the write reads the looked-up record, not the typed slot, so a value given earlier can be offered to the account question), `ev_incident` (answers at once, then a feedback yes/no), `ev_rates` (answers and ends), `ev_callback` with the subgraph `ev_slot` (a choice and a yes/no inside a subgraph). Response ids are unique across `base/` and `sequencing/`, because cases check which responses a turn sent. |
| `confusable/` | cases with `graphs: confusable` | `ev_hours_give` (the customer reports GPU hours; collects a value) and `ev_usage_high` (a complaint that charges or usage are higher than expected). The two share words; only the complaint's 7th example names the GPU hours. |

Tools come from the eval fixture connector `simulator.evals.fixture_connector` (package `evalfx`).
Validate a set with `rengine graph validate tests/fixtures/eval_graphs/base -x simulator.evals.fixture_connector:install`.

The orchestrator keeps both special graphs (`conversation.emergency_graph`, `conversation.handoff_graph`) out of its catalog, so neither starts from a button or a reading. Emergency cases check that `ev_alarm` started, not the route. Cases that need a chat a person owns start it with the set-up button `EV_OWNED_SETUP` (`ev_owned`), a graph whose only node is a `HANDOFF`; its intent says it is never something a customer asks for.

The `declared/` graphs name two vocabulary entries, which the same hook registers: `account_ref` (holds the confirmed customer, `customer_scheme: evalacct`, so it holds the bare 8 digits) and `period` (the month in the customer's words). `ev_pay_acct` confirms the account through `engine.contact.link_customer` with the reference `evalacct:<digits>`.
