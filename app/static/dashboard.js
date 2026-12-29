import { api, el, number, RATINGS, usageTable, usd } from "./common.js";

const $ = (id) => document.getElementById(id);
const CATEGORIES = {
  programs_courses: "Programs and courses", job_opportunities: "Job opportunities", admission_cohorts: "Admission and cohorts",
  career_guidance: "Career guidance", company_founders: "Company and founders", other: "Others",
};
const COLORS = { happy: "var(--good)", neutral: "var(--warning)", not_happy: "var(--critical)" };
const SOURCES = { human: "Human Provided", ai: "AI Evaluated" };
const empty = (text) => el("p", { className: "muted" }, text);
const short = (n) => Intl.NumberFormat("en", { notation: n >= 10000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(n);

function tip(node, text) {
  const box = $("tip");
  const place = (x, y) => {
    box.textContent = text;
    box.hidden = false;
    box.style.left = `${Math.min(x + 12, innerWidth - box.offsetWidth - 8)}px`;
    box.style.top = `${Math.max(8, y - 38)}px`;
  };
  node.addEventListener("pointermove", (e) => place(e.clientX, e.clientY));
  node.addEventListener("focus", () => { const r = node.getBoundingClientRect(); place(r.left, r.top); });
  for (const type of ["pointerleave", "blur"]) node.addEventListener(type, () => { box.hidden = true; });
}

function tiles({ totals, previous }) {
  const change = (key) => {
    if (!previous[key]) return "No earlier data to compare";
    const pct = Math.round((totals[key] / previous[key] - 1) * 100);
    return `${pct >= 0 ? "▲" : "▼"} ${Math.abs(pct)}% vs previous period`;
  };
  $("tiles").replaceChildren(...[["Conversations", "conversations", short], ["Questions asked", "queries", short],
    ["Tokens used", "tokens", short], ["Estimated cost", "cost_usd", (n) => "$" + n.toFixed(n < 1 ? 4 : 2)]]
    .map(([label, key, format]) => el("div", { className: "tile" }, el("span", {}, label), el("b", {}, format(totals[key])),
      el("small", {}, change(key)))));
}

function categories(counts) {
  const rows = Object.keys(CATEGORIES).map((k) => [CATEGORIES[k], counts[k] || 0]).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...rows.map((r) => r[1])), total = rows.reduce((n, r) => n + r[1], 0);
  $("categories").replaceChildren(...(total ? rows.map(([name, n]) => {
    const bar = el("div", { className: "fill" });
    bar.style.width = `${(n / max) * 80}%`;
    const row = el("div", { className: "hbar" }, el("span", {}, name), el("div", { className: "track" }, bar, el("span", {}, String(n))));
    tip(row, `${n} of ${total} questions (${Math.round((n / total) * 100)}%): ${name}`);
    return row;
  }) : [empty("No questions in this period.")]));
}

function sentiment({ sentiment: split, waiting, replies_rated: rated }) {
  const rows = Object.entries(SOURCES).map(([source, label]) => {
    const counts = split[source], total = Object.values(counts).reduce((a, b) => a + b, 0);
    const bar = el("div", { className: "segments" });
    for (const [key, [, name]] of Object.entries(RATINGS)) {
      if (!counts[key]) continue;
      const share = Math.round((counts[key] / total) * 100);
      const part = el("div", { className: key, tabIndex: 0, role: "img", "aria-label": `${name}: ${counts[key]} (${share}%)` },
        share >= 12 ? `${share}%` : "");
      part.style.flex = counts[key];
      if (share < 12) part.style.padding = "0";
      tip(part, `${name}: ${counts[key]} (${share}%)`);
      bar.append(part);
    }
    if (!total) bar.append(el("div", { className: "none" }, "None yet"));
    return el("div", { className: "segment-row" }, el("p", {}, el("span", { className: `badge ${source}` }, label),
      ` ${total} conversation${total === 1 ? "" : "s"}`), bar);
  });
  const legend = el("div", { className: "legend" }, Object.entries(RATINGS).map(([key, [icon, name]]) => {
    const swatch = el("i");
    swatch.style.background = COLORS[key];
    return el("span", {}, swatch, `${icon} ${name}`);
  }));
  const ratedText = Object.entries(RATINGS).map(([k, [, name]]) => `${rated[k]} ${name.toLowerCase()}`).join(", ");
  $("sentiment").replaceChildren(...rows, legend,
    el("p", { className: "muted" }, `Replies rated by users: ${ratedText}. `
      + "A user's own rating always replaces the AI estimate." + (waiting ? ` ${waiting} not evaluated yet.` : "")));
}

function columns(id, daily, key, format) {
  const W = 560, H = 210, left = 56, bottom = 26, top = 18, plot = H - bottom - top;
  const max = Math.max(...daily.map((d) => d[key]));
  if (!max) return $(id).replaceChildren(empty("No usage in this period."));
  const power = 10 ** Math.floor(Math.log10(max));
  const ceiling = [1, 2, 4, 5, 10, 20].map((m) => m * power).find((v) => v >= max * 1.08);
  const svg = (tag, attrs, text) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text) node.textContent = text;
    return node;
  };
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}` });
  for (const share of [0, 0.5, 1]) {
    const y = top + plot * (1 - share);
    root.append(svg("line", { x1: left, x2: W, y1: y, y2: y, stroke: share ? "var(--grid)" : "var(--axis)" }),
      svg("text", { x: left - 8, y: y + 4, "text-anchor": "end" }, format(ceiling * share)));
  }
  const band = (W - left) / daily.length, width = Math.min(24, Math.max(2, band - 2)), every = Math.ceil(daily.length / 7);
  const peak = daily.findIndex((d) => d[key] === max);
  const day = (d) => new Date(`${d}T00:00`).toLocaleDateString([], { day: "numeric", month: "short" });
  daily.forEach((d, i) => {
    const x = left + band * i + (band - width) / 2, h = (d[key] / ceiling) * plot, y = top + plot - h, r = Math.min(4, h, width / 2);
    const hit = svg("rect", { class: "hit", x: left + band * i, y: top, width: band, height: plot, tabindex: 0, role: "img",
      "aria-label": `${day(d.date)}: ${format(d[key])}` });
    tip(hit, `${format(d[key])} · ${day(d.date)}`);
    root.append(hit);
    if (h) root.append(svg("path", { class: "column", "pointer-events": "none",
      d: `M${x} ${y + h}V${y + r}Q${x} ${y} ${x + r} ${y}H${x + width - r}Q${x + width} ${y} ${x + width} ${y + r}V${y + h}Z` }));
    if (i === peak) root.append(svg("text", { x: Math.min(x + width / 2, W - 26), y: y - 5, "text-anchor": "middle" }, format(d[key])));
    if (i % every === 0) root.append(svg("text", { x: x + width / 2, y: H - 6, "text-anchor": "middle" }, day(d.date)));
  });
  $(id).replaceChildren(root, el("details", {}, el("summary", {}, "Show as table"), el("table", {},
    el("tbody", {}, daily.filter((d) => d[key]).map((d) => el("tr", {}, el("td", {}, day(d.date)), el("td", {}, format(d[key]))))))));
}

function sentimentCell(s) {
  if (!s) return ["Not evaluated yet", ""];
  const [icon, name] = RATINGS[s.rating];
  return [`${icon} ${name}`, el("span", { className: `badge ${s.source}`, title: s.reason || "" }, SOURCES[s.source])];
}

function conversations(rows) {
  $("conversations").replaceChildren(rows.length ? el("table", {},
    el("thead", {}, el("tr", {}, ["Conversation", "Questions", "Sentiment", "Source", "Tokens in / out", "Est. cost", "Last active"]
      .map((h) => el("th", {}, h)))),
    el("tbody", {}, rows.map((c) => {
      const link = el("button", { type: "button" }, c.title);
      link.onclick = () => detail(c.id);
      return el("tr", {}, [link, String(c.queries), ...sentimentCell(c.sentiment),
        `${number(c.input_tokens)} / ${number(c.output_tokens)}`, usd(c.cost_usd),
        new Date(c.updated_at).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })]
        .map((v) => el("td", {}, v)));
    }))) : empty("No conversations in this period."));
}

async function detail(id) {
  try {
    const d = await api(`/api/admin/conversations/${id}`);
    $("detail").replaceChildren(el("h2", {}, d.title), el("p", {}, ...sentimentCell(d.sentiment).flatMap((x) => [x, " "]),
      d.sentiment?.reason || ""), el("h3", {}, "Whole conversation"), usageTable(d.usage), el("h3", {}, "Question by question"),
      ...d.queries.map((q) => el("div", { className: "query" }, el("p", {}, el("strong", {}, q.question)),
        el("p", {}, q.reply || "No reply was saved."),
        el("p", { className: "muted" }, [CATEGORIES[q.category] || "Not classified",
          q.rating && `User rated: ${RATINGS[q.rating][1]}`].filter(Boolean).join(" · ")), usageTable(q.usage))));
    $("dialog").showModal();
  } catch (e) { fail(e); }
}

function fail(e) {
  if (e.status === 401) { $("board").hidden = true; $("login").hidden = false; $("password").focus(); } else $("note").textContent = e.message;
}

async function load() {
  $("note").textContent = "Loading…";
  try {
    const data = await api(`/api/admin/overview?days=${$("days").value}`);
    $("login").hidden = true;
    $("board").hidden = false;
    tiles(data);
    categories(data.categories);
    sentiment(data);
    columns("tokens", data.daily, "tokens", short);
    columns("cost", data.daily, "cost_usd", (n) => (n ? "$" + Number(n.toPrecision(2)) : "$0"));
    $("stages").replaceChildren(data.stages.length ? usageTable({ stages: data.stages, cost_usd: data.totals.cost_usd,
      input_tokens: data.stages.reduce((n, s) => n + s.input_tokens, 0),
      output_tokens: data.stages.reduce((n, s) => n + s.output_tokens, 0) }) : empty("No model calls in this period."));
    $("unanswered").replaceChildren(data.unanswered.length ? el("ul", { className: "plain" },
      data.unanswered.map((u) => el("li", {}, u.text))) : empty("None in this period."));
    conversations(data.conversations);
    $("note").textContent = "";
  } catch (e) { fail(e); }
}

$("days").onchange = load;
$("login").onsubmit = async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  try {
    await api("/api/admin/login", { method: "POST", json: { password: $("password").value } });
    $("password").value = "";
    load();
  } catch (error) { $("login-error").textContent = error.message; }
};
load();
