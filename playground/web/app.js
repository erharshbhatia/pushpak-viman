// Web chat page. Vanilla JS, no build step; the API is on the same origin.
// Components: pills for short choices, list cards,
// a rating scale, link cards, a trace panel with the conversation ID, and a text transcript.

(function () {
  const POLL_MS = 1500;
  const SLOW_MS = 8000; // after this, the typing dots get a "still working" line
  const SHORT_LIST = 6; // a list longer than 10 shows this many rows, then "Show all"
  // A link never ends in sentence punctuation: "pay here: https://x/pay/AB12." links to ".../AB12".
  const URL_RE = /(https?:\/\/[^\s]*[^\s.,;:!?)\]}'"])/g;
  const TRAILING_HTTP_URL = /(?:^|\s)(https?:\/\/\S+)\s*$/i;
  const PDF_LABEL = /^(?:Download PDF|Download .+ \(PDF\))$/i;
  const PAY_LINK = /\/pay\/([A-Za-z0-9_-]+)/;
  const SCORE_RE = /^([1-5])(?:\s*[-–:]\s*(.+))?$/;
  // Whole label only, so a real option such as "Other issues" stays a row.
  const ESCAPE_RE = /^(none of (these|the above)|skip|no,? thanks|not now)[.!]?$/i;
  const EMAIL_RE = /^[A-Za-z0-9!#$%&*+/=?^_~-]+(?:\.[A-Za-z0-9!#$%&*+/=?^_~-]+)*@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$/;
  const GUEST_KEY_PREFIX = "guest:";
  const IDENTIFIER_FIELDS = {
    mobile: { label: "Mobile number", placeholder: "+10000000001", inputMode: "tel", maxLength: 24 },
    account: { label: "Account ID", placeholder: "acct-1001", inputMode: "text", maxLength: 64 },
    email: { label: "Email address", placeholder: "name@example.com", inputMode: "email", maxLength: 254 },
    x: { label: "X author ID", placeholder: "X author ID", inputMode: "text", maxLength: 137 },
    facebook: { label: "Facebook author ID", placeholder: "Facebook author ID", inputMode: "text", maxLength: 144 },
  };

  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  };
  // Builds an element from one of the constant icons below (never from server text).
  const icon = (markup) => {
    const span = el("span");
    span.innerHTML = markup;
    return span.firstElementChild;
  };
  const botMark = () => {
    const mark = el("div", "mark", "Aa");
    mark.setAttribute("aria-hidden", "true");
    return mark;
  };
  const newTabLink = (link, url) => {
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener";
    return link;
  };
  const clearMeta = (stack) => stack.querySelector(":scope > .meta")?.remove();
  const CHEVRON = '<svg class="chev" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';
  const CHEVRON_DOWN = '<svg class="chev" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
  const PDF_DOCUMENT = '<svg class="pdf-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8l-5-5zM14 3v5h5M8 12h8M8 16h8"/></svg>';
  const ALERT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>';

  const state = {
    userKey: null,
    conversationId: null,
    cursor: null,
    seen: new Set(),
    pending: new Map(), // message_id -> {stack, bubble, text}
    labels: new Map(), // choice payload -> label, to show a pressed button by its label
    log: [], // transcript lines
    session: 0, // bumped on every chat opening so late answers for an older one are dropped
    busy: false, // a turn (or the session opening) is waiting for its reply
    polling: false,
    pollTimer: null,
    lastGroup: null,
    lastDay: null,
    refocus: false, // put the cursor back in the message box when the reply lands
  };

  // ---------- API ----------

  async function api(path, options) {
    const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = body && body.detail ? JSON.stringify(body.detail) : response.statusText;
      throw new Error(`${response.status} ${detail}`);
    }
    return body;
  }

  const newId = () =>
    (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2));

  // ---------- session ----------

  function newGuestKey() {
    const random = crypto.getRandomValues(new Uint8Array(16));
    const key = Array.from(random, (byte) => byte.toString(16).padStart(2, "0")).join("");
    return GUEST_KEY_PREFIX + key;
  }

  async function openChat(userKey, fresh) {
    stopPolling();
    const session = ++state.session;
    state.userKey = userKey;
    state.conversationId = null;
    state.cursor = null;
    state.seen.clear();
    state.pending.clear();
    state.labels.clear();
    state.log = [];
    state.lastGroup = null;
    state.lastDay = null;
    $("thread").replaceChildren();
    $("trace-list").replaceChildren();
    setConversation(null);
    $("side-user").hidden = false;
    $("side-user-key").textContent = userKey.startsWith(GUEST_KEY_PREFIX) ? "Webchat" : userKey;
    for (const id of ["new-conversation", "download"]) $(id).disabled = false;
    setBusy(true);
    try {
      const feed = await api("/v1/chat/sessions", { method: "POST", body: JSON.stringify({ user_key: userKey, new: fresh }) });
      if (session !== state.session) return; // another chat opened meanwhile
      setConversation(feed.conversation_id);
      if (fresh) systemNote("New conversation started");
      applyFeed(feed);
      scrollDown(); // a reopened chat starts at its latest message
    } catch (error) {
      if (session === state.session) {
        toast(`Could not open the chat: ${error.message}`);
      }
    } finally {
      if (session === state.session) {
        setBusy(false);
        if (state.userKey) {
          startPolling();
          $("text-input").focus();
        }
      }
    }
  }

  function asTestUserKey(type, value) {
    const identifier = value.trim();
    if (!identifier || identifier.length > IDENTIFIER_FIELDS[type].maxLength) return null;
    if (type === "mobile") {
      const compact = identifier.replace(/[\s()-]/g, "");
      return /^\+?[0-9]{8,15}$/.test(compact) ? compact.replace(/^\+/, "") : null;
    }
    if (type === "account") return /^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(identifier) ? identifier : null;
    if (type === "email") {
      return identifier.split("@", 1)[0].length <= 64 && EMAIL_RE.test(identifier) ? identifier : null;
    }
    const prefix = `social:${type}:`;
    const authorId = identifier.startsWith(prefix) ? identifier.slice(prefix.length) : identifier;
    return /^[A-Za-z0-9_.-]{1,128}$/.test(authorId) ? prefix + authorId : null;
  }

  // While a reply is on its way the message box, Send and ☰ are disabled.
  function setBusy(on) {
    state.busy = on;
    for (const id of ["text-input", "send", "menu"]) $(id).disabled = on || !state.userKey;
    $("text-input").placeholder = on ? "Assistant is replying…" : "Type your question…";
    showTyping(on);
  }

  function setConversation(id) {
    state.conversationId = id;
    $("conversation-id").textContent = id || "Not started";
    $("conversation-copy").disabled = !id;
  }

  // ---------- turns ----------

  async function send(body, shownText) {
    if (!state.userKey || state.busy) return;
    foldOpenChoices();
    const messageId = `web-${newId()}`;
    const view = renderInbound(shownText, null, true);
    scrollDown(); // the customer just sent this, so show it wherever they were
    state.pending.set(messageId, view);
    await post(body, messageId, view);
  }

  async function post(body, messageId, view) {
    if (state.busy) return; // one turn at a time; a Retry tapped mid-turn waits for the next tap
    const session = state.session;
    view.stack.querySelector(":scope > .failed")?.remove();
    setMeta(view.stack, "Sending…");
    setBusy(true);
    try {
      const feed = await api("/v1/chat/turns", {
        method: "POST",
        body: JSON.stringify({ user_key: state.userKey, message_id: messageId, after: state.cursor, ...body }),
      });
      // New conversation (or another log-in) while this turn ran: its reply belongs to the old one.
      if (session !== state.session) return;
      applyFeed(feed);
      if (feed.queued) toast("Your message is queued; the reply will follow.");
    } catch (error) {
      if (session !== state.session) return;
      // Retry sends the same message_id, so the engine never handles the message twice.
      view.bubble.classList.add("sending");
      clearMeta(view.stack);
      const failed = el("div", "failed");
      failed.append(icon(ALERT), document.createTextNode("Not sent · "));
      const retry = el("button", null, "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => post(body, messageId, view));
      failed.append(retry);
      view.stack.append(failed);
    } finally {
      if (session === state.session) {
        setBusy(false);
        if (state.refocus) $("text-input").focus();
        state.refocus = false;
      }
    }
  }

  function applyFeed(feed) {
    // The engine's UUIDv7 cursor only moves forward.
    if (feed.cursor && (!state.cursor || feed.cursor > state.cursor)) state.cursor = feed.cursor;
    const follow = nearBottom(); // measured before drawing: a long list mustn't decide it
    let drawn = 0;
    for (const message of feed.messages) {
      if (state.seen.has(message.id)) continue;
      state.seen.add(message.id);
      drawn += 1;
      if (message.direction === "in") {
        const pending = message.message_id && state.pending.get(message.message_id);
        if (pending) {
          pending.bubble.classList.remove("sending");
          setMeta(pending.stack, time(message.at));
          state.pending.delete(message.message_id);
          logLine(message.at, "You", pending.text);
        } else {
          const text = message.text || state.labels.get(message.button) || message.button || "";
          renderInbound(text, message.at, false);
        }
      } else {
        renderOutbound(message);
        renderTrace(message);
      }
    }
    // The poll runs every 1.5 s; an empty answer (or a customer reading older messages) must not
    // move the view.
    if (drawn && follow) scrollDown();
  }

  // ---------- polling ----------

  function startPolling() {
    stopPolling();
    state.pollTimer = setInterval(poll, POLL_MS);
  }

  function stopPolling() {
    if (state.pollTimer) clearInterval(state.pollTimer);
    state.pollTimer = null;
  }

  async function poll() {
    if (!state.userKey || state.busy || state.polling) return;
    const session = state.session;
    state.polling = true;
    try {
      const feed = await pollTestChat();
      if (session === state.session && !state.busy) applyFeed(feed);
    } catch {
      // The next poll tries again.
    } finally {
      state.polling = false;
    }
  }

  function pollTestChat() {
    const query = new URLSearchParams({ user_key: state.userKey });
    if (state.cursor) query.set("after", state.cursor);
    return api(`/v1/chat/messages?${query}`);
  }

  // ---------- thread ----------

  function time(iso) {
    const date = iso ? new Date(iso) : new Date();
    return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  function group(who) {
    if (state.lastGroup && state.lastGroup.dataset.who === who && state.lastGroup.isConnected) {
      return state.lastGroup.querySelector(".stack");
    }
    const node = el("div", `group ${who}`);
    node.dataset.who = who;
    if (who === "bot") node.append(botMark());
    const stack = el("div", "stack");
    node.append(stack);
    insert(node);
    state.lastGroup = node;
    return stack;
  }

  function setMeta(stack, text) {
    clearMeta(stack);
    stack.append(el("div", "meta", text));
  }

  function systemNote(text) {
    markDay(null);
    state.lastGroup = null;
    insert(el("div", "sys", text));
  }

  // Day divider ("Today", "Yesterday", "3 Dec 2026") before the first message of each day.
  function markDay(at) {
    const date = at ? new Date(at) : new Date();
    const key = date.toDateString();
    if (key === state.lastDay) return;
    state.lastDay = key;
    state.lastGroup = null;
    insert(el("div", "day", dayLabel(date)));
  }

  function dayLabel(date) {
    const today = new Date();
    const yesterday = new Date(today);
    yesterday.setDate(today.getDate() - 1);
    if (date.toDateString() === today.toDateString()) return "Today";
    if (date.toDateString() === yesterday.toDateString()) return "Yesterday";
    return date.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
  }

  function insert(node) {
    const thread = $("thread");
    $("empty")?.remove();
    const typing = thread.querySelector(".typing-group");
    if (typing && node !== typing) thread.insertBefore(node, typing);
    else thread.append(node);
  }

  function renderInbound(text, at, pending) {
    markDay(at);
    const stack = group("me");
    const bubble = el("div", "bubble" + (pending ? " sending" : ""), text);
    clearMeta(stack);
    stack.append(bubble);
    if (!pending) {
      setMeta(stack, time(at));
      logLine(at, "You", text);
    }
    return { stack, bubble, text };
  }

  function linkified(text, into) {
    // split() with one capture group alternates text, link, text, link…
    (text || "").split(URL_RE).forEach((part, index) => {
      if (index % 2 === 1) into.append(newTabLink(el("a", null, part), part));
      else if (part) into.append(document.createTextNode(part));
    });
    return into;
  }

  function isPdfUrl(url, labeledPdf = false) {
    try {
      const { protocol, pathname } = new URL(url);
      return (protocol === "http:" || protocol === "https:") && (labeledPdf || /\.pdf$/i.test(pathname));
    } catch (_) {
      return false;
    }
  }

  function pdfLink(line) {
    // Keep the whole destination on a document's own line, including signed query parameters.
    const match = TRAILING_HTTP_URL.exec(line);
    if (!match) return null;
    const title = line.slice(0, match.index).trim();
    if (/https?:\/\//i.test(title)) return null;
    if (!isPdfUrl(match[1], PDF_LABEL.test(title))) return null;
    return { url: match[1], title: title || "Download PDF" };
  }

  function appendReplyText(text, stack) {
    let lines = [];
    for (const line of text.split(/\r?\n/)) {
      const pdf = pdfLink(line);
      if (!pdf) {
        lines.push(line);
        continue;
      }
      const details = lines.join("\n");
      if (details.trim()) stack.append(textBubble(details));
      lines = [];

      const card = newTabLink(el("a", "card pdf-card"), pdf.url);
      card.rel = "noopener noreferrer";
      card.append(icon(PDF_DOCUMENT), el("span", "card-title", pdf.title), icon(CHEVRON));
      stack.append(card);
    }
    const remaining = lines.join("\n");
    if (remaining.trim()) stack.append(textBubble(remaining));
  }

  function renderChoices(choices) {
    for (const choice of choices) state.labels.set(choice.payload, choice.label);
    return choiceView(choices);
  }

  function renderOutbound(message) {
    markDay(message.at);
    const stack = group("bot");
    clearMeta(stack);
    if (message.text) appendReplyText(message.text, stack);
    const choices = message.choices || [];
    if (choices.length) stack.append(renderChoices(choices));
    const card = linkCard(message);
    if (card) stack.append(card);
    setMeta(stack, time(message.at));
    logLine(message.at, "Assistant", message.text || "", choices.map((c) => c.label), message.link);
  }

  function textBubble(text) {
    const bubble = el("div", "bubble");
    const body = linkified(text, el("div", "body"));
    bubble.append(body);
    if (text.length > 420) {
      body.classList.add("clamp");
      const more = el("button", "read-more", "Read more");
      more.type = "button";
      more.addEventListener("click", () => {
        const open = body.classList.toggle("clamp") === false;
        more.textContent = open ? "Show less" : "Read more";
      });
      bubble.append(more);
      // Short enough after all (few line breaks): drop the button once laid out.
      requestAnimationFrame(() => {
        if (body.scrollHeight <= body.clientHeight + 1) {
          body.classList.remove("clamp");
          more.remove();
        }
      });
    }
    return bubble;
  }

  // ---------- choices ----------

  function choiceView(choices) {
    const rating = asRating(choices);
    if (rating) return ratingView(rating);
    const hasDescriptions = choices.some((c) => c.description);
    if (!hasDescriptions && choices.length <= 3) return pillsView(choices);
    return listView(choices);
  }

  function pick(box, choice) {
    // Picked with the keyboard: the cursor goes back to the message box once the reply lands.
    // Tapped: it doesn't, so a phone's keyboard doesn't pop up.
    state.refocus = Boolean(document.activeElement?.matches(":focus-visible"));
    box.remove();
    send({ button: choice.payload }, choice.label);
  }

  // "None of these", "Skip": a quiet link under the card instead of a row or score.
  function quietButton(box, choice) {
    const quiet = el("button", "quiet", choice.label);
    quiet.type = "button";
    quiet.addEventListener("click", () => pick(box, choice));
    return quiet;
  }

  function pillsView(choices) {
    const box = el("div", "pills choices");
    for (const choice of choices) {
      const button = el("button", "pill", choice.label);
      button.type = "button";
      button.addEventListener("click", () => pick(box, choice));
      box.append(button);
    }
    return box;
  }

  function listView(choices) {
    const last = choices[choices.length - 1];
    const escape = choices.length > 1 && ESCAPE_RE.test(last.label.trim()) ? last : null;
    const rows = escape ? choices.slice(0, -1) : choices;
    const foldRows = rows.length > 10;
    const box = el("div", "choice-list choices");
    const list = el("div", "list");
    rows.forEach((choice, index) => {
      const row = el("button", "row");
      row.type = "button";
      const main = el("span", "row-main");
      main.append(el("span", "row-label", choice.label));
      if (choice.description) main.append(el("span", "row-desc", choice.description));
      row.append(main, icon(CHEVRON));
      row.addEventListener("click", () => pick(box, choice));
      if (foldRows && index >= SHORT_LIST) row.hidden = true;
      list.append(row);
    });
    if (foldRows) {
      const more = el("button", "row more-row");
      more.type = "button";
      const main = el("span", "row-main");
      main.append(el("span", "row-label", `Show all ${rows.length}`));
      more.append(main, icon(CHEVRON_DOWN));
      more.addEventListener("click", () => {
        for (const row of list.querySelectorAll(".row[hidden]")) row.hidden = false;
        more.remove();
      });
      list.append(more);
    }
    box.append(list);
    if (escape) box.append(quietButton(box, escape));
    return box;
  }

  // The rating question as the feedback flow sends it: "1 - Poor", "2", "3", "4", "5 - Excellent",
  // in that order, plus at most one escape such as "Skip". Only 1 and 5 may carry a word, so a
  // numbered menu ("2 - View usage") or a sixth real option ("Main menu") stays a list.
  function asRating(choices) {
    if (choices.length < 5 || choices.length > 6) return null;
    const scores = choices.slice(0, 5);
    const ends = {};
    for (const [index, choice] of scores.entries()) {
      const n = index + 1;
      const match = choice.label.trim().match(SCORE_RE);
      if (!match || Number(match[1]) !== n) return null;
      if (match[2]) {
        if (n !== 1 && n !== 5) return null;
        ends[n] = match[2].trim();
      }
    }
    const skip = choices[5] || null;
    if (skip && !ESCAPE_RE.test(skip.label.trim())) return null;
    return { scores, skip, low: ends[1] || null, high: ends[5] || null };
  }

  function ratingView({ scores, skip, low, high }) {
    const box = el("div", "rating-wrap choices");
    const card = el("div", "rating");
    const scale = el("div", "scale");
    const words = { 1: low, 5: high }; // the flow's own end words, not ours
    const highlightUpTo = (n) => [...scale.children].forEach((b, j) => b.classList.toggle("hot", j < n));
    scores.forEach((choice, index) => {
      const n = index + 1;
      const button = el("button", "score", String(n));
      button.type = "button";
      button.setAttribute("aria-label", words[n] ? `${n} ${words[n]}` : String(n));
      button.addEventListener("mouseenter", () => highlightUpTo(n));
      button.addEventListener("focus", () => highlightUpTo(n));
      button.addEventListener("click", () => pick(box, choice));
      scale.append(button);
    });
    scale.addEventListener("mouseleave", () => highlightUpTo(0));
    scale.addEventListener("focusout", () => highlightUpTo(0));
    card.append(scale);
    if (low || high) {
      const ends = el("div", "ends");
      ends.append(el("span", null, low || ""), el("span", null, high || ""));
      card.append(ends);
    }
    box.append(card);
    if (skip) box.append(quietButton(box, skip));
    return box;
  }

  // Choices answer the question they came with; once the customer sends anything, they go.
  function foldOpenChoices() {
    for (const box of $("thread").querySelectorAll(".choices")) box.remove();
  }

  // ---------- link card ----------

  function linkCard(message) {
    let url = null;
    let title = null;
    let description = null;
    if (message.link && /^https?:\/\//i.test(message.link.url || "")) {
      ({ url, title, description } = message.link);
    } else {
      const paymentText = (message.text || "").split(/\r?\n/).filter((line) => !pdfLink(line)).join("\n");
      const pay = paymentText.match(URL_RE)?.find((u) => PAY_LINK.test(u) && !isPdfUrl(u));
      if (!pay) return null;
      url = pay;
      title = "Payment link";
      description = `ref ${pay.match(PAY_LINK)[1]}`;
    }
    const card = el("div", "card");
    card.append(el("div", "card-title", title || url));
    if (description) card.append(el("div", "card-sub", description));
    card.append(newTabLink(el("a", "btn btn-primary", PAY_LINK.test(url) ? "Pay now" : "Open"), url));
    return card;
  }

  // ---------- typing ----------

  let slowTimer = null;
  function showTyping(on) {
    const thread = $("thread");
    const existing = thread.querySelector(".typing-group");
    if (on && !existing) {
      clearTimeout(slowTimer);
      const follow = nearBottom();
      const node = el("div", "group bot typing-group");
      const stack = el("div", "stack");
      const dots = el("div", "typing");
      // Spoken once by the thread's live region; the dots themselves are decoration.
      dots.append(el("span", "sr", "Assistant is typing"), el("i"), el("i"), el("i"));
      stack.append(dots);
      node.append(botMark(), stack);
      thread.append(node);
      slowTimer = setTimeout(() => stack.append(el("div", "typing-late", "Still working on it…")), SLOW_MS);
      if (follow) scrollDown();
    } else if (!on) {
      clearTimeout(slowTimer);
      existing?.remove();
    }
  }

  function scrollDown() {
    const box = $("scroll");
    box.scrollTop = box.scrollHeight;
  }

  // At (or within a line of) the end of the chat. Scrolled further up, the customer is reading
  // older messages, and new ones arrive below without moving the view.
  function nearBottom() {
    const box = $("scroll");
    return box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  }

  // ---------- trace ----------

  function copyButton(value, label) {
    const button = el("button", "copy-btn", "Copy");
    button.type = "button";
    button.setAttribute("aria-label", `Copy ${label}`);
    button.addEventListener("click", () => copy(value, button));
    return button;
  }

  async function copy(value, button) {
    try {
      await navigator.clipboard.writeText(value);
      button.textContent = "Copied";
      setTimeout(() => (button.textContent = "Copy"), 1200);
    } catch (_) {
      toast(value);
    }
  }

  function renderTrace(message) {
    const meta = message.meta || { source: "system" };
    const item = el("li", "trace-item");
    const text = el("div", "ti-text");
    text.append(el("span", "ti-time", time(message.at)), document.createTextNode(message.text || ""));
    item.append(text);
    const badges = el("div", "badges");
    if (meta.source === "turn") {
      badges.append(el("span", "badge", meta.layer || "?"), el("span", "badge", meta.act || "?"));
      if (meta.shortcut) badges.append(el("span", "badge quiet-badge", meta.shortcut));
    } else {
      badges.append(el("span", "badge quiet-badge", "background / opening"));
    }
    item.append(badges);
    if (meta.target_graph) item.append(el("div", "ti-row", `graph ${meta.target_graph}`));
    if (meta.policy_rule) item.append(el("div", "ti-row", `rule ${meta.policy_rule}`));
    if (meta.traversal_id) {
      item.append(el("div", "ti-row", `traversal ${meta.traversal_id}`));
      const cmd = `uv run rengine traversal show ${meta.traversal_id}`;
      const row = el("div", "ti-cmd");
      row.append(el("code", null, cmd), copyButton(cmd, "traversal command"));
      item.append(row);
    }
    $("trace-list").prepend(item);
  }

  function setTrace(open) {
    $("app").classList.toggle("trace-open", open);
    $("trace-toggle").setAttribute("aria-pressed", String(open));
  }

  // ---------- transcript ----------

  function logLine(at, who, text, options, link) {
    state.log.push({ at: at || new Date().toISOString(), who, text, options: options || [], link: link || null });
  }

  function downloadTranscript() {
    const now = new Date();
    const lines = [
      "Chat transcript",
      `Conversation: ${state.conversationId || "-"}`,
      state.userKey?.startsWith(GUEST_KEY_PREFIX) ? "Channel: Webchat" : `Mobile: ${state.userKey || "-"}`,
      `Downloaded: ${now.toLocaleString()}`,
      "",
    ];
    for (const entry of state.log) {
      lines.push(`[${new Date(entry.at).toLocaleString()}] ${entry.who}: ${entry.text}`);
      if (entry.options.length) lines.push(`    Options: ${entry.options.join(" | ")}`);
      if (entry.link) lines.push(`    Link: ${entry.link.title ? entry.link.title + " " : ""}${entry.link.url}`);
    }
    const blob = new Blob([lines.join("\n") + "\n"], { type: "text/plain;charset=utf-8" });
    const a = el("a");
    a.href = URL.createObjectURL(blob);
    a.download = `chat-${now.toISOString().slice(0, 10)}.txt`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ---------- toast ----------

  let toastTimer = null;
  function toast(text) {
    const node = $("toast");
    node.textContent = text;
    node.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.remove("show"), 3000);
  }

  // ---------- wiring ----------

  $("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("text-input");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    state.refocus = true;
    send({ text }, text);
  });

  $("menu").addEventListener("click", (event) => {
    state.refocus = event.currentTarget.matches(":focus-visible");
    send({ text: "menu" }, "menu");
  });

  const identifierType = $("identifier-type");
  const identifierInput = $("identifier-input");
  identifierType.addEventListener("change", () => {
    const type = identifierType.value;
    const isWebchat = type === "webchat";
    $("identifier-entry").hidden = isWebchat;
    identifierInput.disabled = isWebchat;
    identifierInput.setCustomValidity("");
    if (isWebchat) {
      openChat(newGuestKey(), false);
      return;
    }
    const field = IDENTIFIER_FIELDS[type];
    identifierInput.placeholder = field.placeholder;
    identifierInput.inputMode = field.inputMode;
    identifierInput.maxLength = field.maxLength;
    identifierInput.setAttribute("aria-label", field.label);
  });
  identifierInput.addEventListener("input", () => identifierInput.setCustomValidity(""));
  $("identifier-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const type = identifierType.value;
    if (type === "webchat") return;
    const userKey = asTestUserKey(type, identifierInput.value);
    if (userKey === null) {
      identifierInput.setCustomValidity(`Enter a valid ${IDENTIFIER_FIELDS[type].label}.`);
      identifierInput.reportValidity();
      return;
    }
    openChat(userKey, false);
  });

  $("new-conversation").addEventListener("click", () => {
    if (state.userKey) openChat(state.userKey, true);
  });

  $("download").addEventListener("click", downloadTranscript);
  $("trace-toggle").addEventListener("click", () => setTrace(!$("app").classList.contains("trace-open")));
  $("trace-close").addEventListener("click", () => setTrace(false));
  $("conversation-copy").addEventListener("click", (event) => {
    if (state.conversationId) copy(state.conversationId, event.currentTarget);
  });
})();
