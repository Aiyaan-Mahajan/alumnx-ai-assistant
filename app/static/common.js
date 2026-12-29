// Small helpers shared by the chat and the dashboard.
// Text always goes in through textContent, so model output can never run as HTML.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node && key !== "style") node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export async function api(path, options = {}) {
  if (options.json) {
    options = { ...options, body: JSON.stringify(options.json), headers: { "Content-Type": "application/json" } };
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
    error.status = response.status;
    throw error;
  }
  return data;
}

export const number = (n) => n.toLocaleString("en-IN");
export const usd = (n) => "$" + (n >= 1 || n === 0 ? n.toFixed(2) : n.toFixed(5));
export const STAGES = {
  understand: "Understand question", answer: "Write answer", resume_analysis: "Read resume", job_ranking: "Rank jobs",
  memory_summary: "Summarise history", sentiment: "Estimate sentiment", kb_search: "Search Knowledge Base",
  kb_index: "Index Knowledge Base (once)",
};
export const RATINGS = { happy: ["😊", "Happy"], neutral: ["😐", "Neutral"], not_happy: ["🙁", "Not happy"] };

export function usageTable(usage) {
  const row = (tag, cells) => el("tr", {}, cells.map((c) => el(tag, {}, c)));
  return el("div", { className: "scroll" }, el("table", {},
    el("thead", {}, row("th", ["Stage", "Calls", "Input", "Output", "Est. cost"])),
    el("tbody", {}, usage.stages.map((s) => row("td",
      [STAGES[s.stage] || s.stage, number(s.calls), number(s.input_tokens), number(s.output_tokens), usd(s.cost_usd)]))),
    el("tfoot", {}, row("th", ["Total", number(usage.stages.reduce((n, s) => n + s.calls, 0)),
      number(usage.input_tokens), number(usage.output_tokens), usd(usage.cost_usd)]))));
}
