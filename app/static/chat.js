import { api, el, number, RATINGS, usageTable, usd } from "./common.js";

const $ = (id) => document.getElementById(id);
const box = $("messages");
const STARTERS = ["What programs does Alumnx AI Labs offer?", "When does the next cohort start?",
  "How do I become an AI engineer?", "Can you review my resume and suggest jobs?"];
let current = null; // id of the open conversation
let busy = false;

function richText(text) {
  const inline = (line) => line.split(/(\*\*[^*]+\*\*|https?:\/\/[^\s)]+)/).filter(Boolean).map((part) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) return el("strong", {}, part.slice(2, -2));
    if (/^https?:/.test(part)) return el("a", { href: part, target: "_blank", rel: "noopener noreferrer" }, part);
    return part;
  });
  const nodes = [];
  let list = null;
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*[-*•]\s+(.*)/);
    if (item) {
      if (!list) nodes.push(list = el("ul"));
      list.append(el("li", {}, inline(item[1])));
    } else {
      list = null;
      if (line.trim()) nodes.push(el("p", {}, inline(line)));
    }
  }
  return nodes;
}

function jobCard(job) {
  const safe = /^https?:\/\//.test(job.url);
  return el("article", { className: "job" },
    el("header", {}, el("h3", {}, job.title), job.score && el("span", { className: "fit" }, `${job.score}% fit`)),
    el("p", { className: "where" }, [job.company, job.location].filter(Boolean).join(" · ")),
    el("p", {}, job.reason),
    job.missing_skills.length ? el("p", {}, el("strong", {}, "To strengthen: "), job.missing_skills.join(", ")) : null,
    safe && el("a", { href: job.url, target: "_blank", rel: "noopener noreferrer" }, "View job ↗"));
}

function rateRow(message) {
  const row = el("div", { className: "rate", role: "group", "aria-label": "Rate this reply" });
  for (const [key, [icon, label]] of Object.entries(RATINGS)) {
    const button = el("button", { type: "button", "aria-pressed": String(message.rating === key) }, `${icon} ${label}`);
    button.onclick = async () => {
      try {
        await api(`/api/messages/${message.id}/feedback`, { method: "PUT", json: { rating: key } });
        for (const b of row.children) b.setAttribute("aria-pressed", String(b === button));
      } catch (e) { notice(e.message); }
    };
    row.append(button);
  }
  return row;
}

function bubble(m) {
  const { file, jobs, sources, error } = m.payload;
  const time = new Date(m.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const node = el("div", { className: `msg ${m.role}` });
  if (file) {
    node.append(el("div", { className: "file" }, el("span", { "aria-hidden": "true" }, "📄"),
      el("div", {}, file.name, el("small", {}, file.size ? `${Math.max(1, Math.round(file.size / 1024))} KB` : ""))));
  } else node.append(...richText(m.text));
  if (jobs) node.append(...jobs.map(jobCard));
  if (sources?.length) {
    const names = sources.map((s) => s.split(" > ").pop());
    node.append(el("div", { className: "source" }, `From the Knowledge Base: ${names.join("; ")}`));
  }
  const meta = el("div", { className: "meta" });
  if (m.usage?.stages.length) {
    const button = el("button", { type: "button", className: "tokens" },
      `${number(m.usage.input_tokens + m.usage.output_tokens)} tokens · ${usd(m.usage.cost_usd)}`);
    button.onclick = () => showUsage("Usage for this question", m.usage);
    meta.append(button);
  }
  meta.append(time, m.role === "user" ? " ✓✓" : "");
  node.append(meta);
  if (m.role === "assistant" && !error && m.id) node.append(rateRow(m));
  return node;
}

let lastDay = "";
function show(m) {
  const day = new Date(m.created_at).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
  if (day !== lastDay) box.append(el("div", { className: "day" }, lastDay = day));
  const node = bubble(m);
  box.append(node);
  return node;
}

function notice(text) {
  const node = el("div", { className: "day", role: "alert" }, text);
  box.append(node);
  node.scrollIntoView({ block: "end" });
}

function showUsage(title, usage) {
  $("dialog-body").replaceChildren(el("h2", {}, title), usageTable(usage),
    el("p", {}, "Costs are estimates from public model prices. Thinking tokens count as output."));
  $("dialog").showModal();
}

function welcome() {
  box.replaceChildren(
    el("div", { className: "msg assistant" }, richText("Hi! I'm the Alumnx AI Labs assistant. Ask me about programs, "
      + "cohorts and AI careers, or upload your resume with 📎 and I'll find jobs that fit you.")),
    el("div", { className: "starters" }, STARTERS.map((s) => {
      const button = el("button", { type: "button" }, s);
      button.onclick = () => send(s);
      return button;
    })));
  lastDay = "";
  $("usage").hidden = true;
}

async function refreshList() {
  const { conversations, resume_on_file: hasResume } = await api("/api/conversations");
  $("resume-state").textContent = hasResume ? "Your resume profile is saved. The file itself is not kept."
    : "No resume shared yet.";
  $("chat-list").replaceChildren(...(conversations.length ? conversations.map((c) => {
    const button = el("button", { type: "button" }, el("b", {}, c.title),
      el("span", {}, new Date(c.updated_at).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })));
    if (c.id === current) button.setAttribute("aria-current", "true");
    button.onclick = () => open(c.id);
    return button;
  }) : [el("p", {}, "Your chats will appear here.")]));
  return conversations;
}

async function open(id) {
  if (busy) return;
  document.body.classList.remove("show-list");
  try {
    const { messages } = await api(`/api/conversations/${id}`);
    current = id;
    box.replaceChildren();
    lastDay = "";
    messages.forEach(show);
    $("usage").hidden = false;
    box.scrollTop = box.scrollHeight;
    await refreshList();
  } catch (e) { notice(e.message); }
}

async function deliver(preview, path, options) {
  if (busy) return;
  busy = true;
  $("send").disabled = $("attach").disabled = true;
  $("status").textContent = "typing…";
  if (!current) { box.replaceChildren(); lastDay = ""; }
  const mine = show({ role: "user", created_at: new Date().toISOString(), ...preview });
  const typing = el("div", { className: "msg assistant typing", "aria-label": "Assistant is typing" }, el("i"), el("i"), el("i"));
  box.append(typing);
  box.scrollTop = box.scrollHeight;
  try {
    if (!current) current = (await api("/api/conversations", { method: "POST" })).id;
    const { reply } = await api(`/api/conversations/${current}/${path}`, options);
    typing.remove();
    const node = show(reply);
    node.scrollIntoView({ block: node.offsetHeight > box.clientHeight ? "start" : "end" });
    $("usage").hidden = false;
    refreshList().catch(() => {});
  } catch (e) {
    typing.remove();
    mine.remove();
    if (preview.text && !preview.payload.file) $("text").value = preview.text; // nothing typed is lost
    notice(e.message);
  } finally {
    busy = false;
    $("send").disabled = $("attach").disabled = false;
    $("status").textContent = "online";
  }
}

const send = (text) => deliver({ text, payload: {} }, "messages", { method: "POST", json: { text } });

function grow() {
  $("text").style.height = "auto";
  $("text").style.height = `${$("text").scrollHeight + 2}px`;
}

$("composer").onsubmit = (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text || busy) return;
  $("text").value = "";
  grow();
  send(text);
};
$("text").oninput = grow;
$("text").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
};
$("attach").onclick = () => $("file").click();
$("file").onchange = () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) return notice("That file is larger than 5 MB. Please choose a smaller one.");
  const body = new FormData();
  body.append("file", file);
  deliver({ text: file.name, payload: { file: { name: file.name, size: file.size } } }, "resume", { method: "POST", body });
};
$("back").onclick = () => document.body.classList.add("show-list");
$("new-chat").onclick = () => {
  if (busy) return;
  current = null;
  document.body.classList.remove("show-list");
  welcome();
  refreshList().catch(() => {});
  $("text").focus();
};
$("usage").onclick = async () => {
  try {
    showUsage("Usage for this conversation", (await api(`/api/conversations/${current}`)).usage);
  } catch (e) { notice(e.message); }
};
$("delete-data").onclick = async () => {
  if (busy || !confirm("Delete all your chats, your resume profile and your ratings? This can't be undone.")) return;
  try {
    await api("/api/me", { method: "DELETE" });
    location.reload();
  } catch (e) { notice(e.message); }
};

welcome();
refreshList().then((list) => { if (list.length) open(list[0].id); }).catch((e) => notice(e.message));
