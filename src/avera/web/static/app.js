"use strict";
const $ = (id) => document.getElementById(id);
const GATE = { block: "Blocked", review: "Needs review", pass: "Passed" };
const GATE_SHORT = { block: "Block", review: "Review", pass: "Pass" };
const ACRONYMS = new Set(["bms", "adas", "etcs", "fadec", "fcc"]);
let request = 0;
let shown = null;

// Text always goes in as text nodes: reports carry names written by other people.
function el(tag, attrs = {}, ...children) {
  const svg = ["svg", "line", "text", "circle", "polyline"].includes(tag);
  const node = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "onclick") node.addEventListener("click", value);
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
const words = (s) => String(s).replaceAll("_", " ");
const sentence = (s) => { const t = words(s); return t.charAt(0).toUpperCase() + t.slice(1); };
const title = (name) => {
  const t = name.split("-").map((w) => (ACRONYMS.has(w) ? w.toUpperCase() : w)).join(" ");
  return t.charAt(0).toUpperCase() + t.slice(1);
};
// "max_cell_temp_c" in C reads as "Max cell temp, C".
const signalName = ({ signal, unit }) => {
  const suffix = `_${unit.toLowerCase()}`;
  return `${sentence(signal.endsWith(suffix) ? signal.slice(0, -suffix.length) : signal)}, ${unit}`;
};
const num = (v) => (v === null || v === undefined ? "No result" : String(Number(Number(v).toFixed(4))));
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const panel = (heading, ...children) => el("section", { class: "panel" }, el("h2", {}, heading), ...children);

async function getJson(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "AVERA could not answer.");
  return data;
}

function explain(report) {
  const broken = report.introduced_failures.length;
  const over = report.threshold_evidence.filter((t) => t.current_passed === false && t.baseline_passed !== false).length;
  const old = report.preexisting_failures.length;
  switch (report.verdict) {
    case "confirmed_regression": {
      const facts = [];
      if (broken) facts.push(`${count(broken, "test", "tests")} passed before and ${broken === 1 ? "fails" : "fail"} now.`);
      if (over) facts.push(`${count(over, "requirement limit is", "requirement limits are")} newly broken.`);
      return ["This change broke something that worked", facts.join(" ")];
    }
    case "successful_change": return ["This change broke nothing that was tested", "Tests that passed before still pass."];
    case "preexisting_failure": return ["This failure was there before the change", `${count(old, "test", "tests")} failed both before and after.`];
    case "insufficient_evidence": return ["There is not enough evidence to decide", "Some results are missing, so a person has to look."];
    case "possible_regression": return ["This change may have broken something", "The signs point to a regression, but the proof is not complete."];
    case "worsened_preexisting_failure": return ["A failure that was already there got worse", `${count(old, "test", "tests")} failed before the change too, and the measured values are worse now.`];
    case "environment_failure": return ["The test environment failed, not the change", "Fix the environment and run the tests again."];
    case "requirements_coverage_gap": return ["Some requirements were not tested", "No result covers them, so the change cannot be approved by rules alone."];
    case "expected_change": return ["This change did what was expected", "No working test was broken."];
    default: return [sentence(report.verdict), ""];
  }
}

function verdict(review) {
  const r = review.report;
  const [headline, lead] = explain(r);
  const facts = [["Verdict", words(r.verdict)], ["Risk", words(r.risk)], ["Confidence score", num(r.confidence_score)]];
  if (r.affected_files.length) facts.push([r.affected_files.length === 1 ? "Affected file" : "Affected files", r.affected_files.join(", ")]);
  return el("section", { class: `panel verdict is-${review.gate}` },
    el("span", { class: `status ${review.gate}` }, GATE[review.gate] || review.gate),
    el("h1", {}, headline),
    lead ? el("p", { class: "lead" }, lead) : null,
    el("dl", { class: "facts" }, ...facts.map(([k, v]) => el("div", {}, el("dt", {}, k), el("dd", {}, v)))));
}

function tests(report) {
  const groups = [["Passed before, fails now", report.introduced_failures], ["Failed before and after", report.preexisting_failures]];
  return groups.filter(([, list]) => list.length).map(([heading, list]) =>
    panel(heading, el("ul", {}, ...list.map((t) => el("li", {}, el("code", {}, t.test_id))))));
}

function requirements(report) {
  if (!report.threshold_evidence.length) return null;
  const names = new Map(report.affected_requirements.map((r) => [r.id, r.requirement]));
  // Broken limits first, then unknown, then the ones that hold.
  const rank = (t) => (t.current_passed === false ? 0 : t.current_passed === null ? 1 : 2);
  const ordered = [...report.threshold_evidence].sort((a, b) => rank(a) - rank(b));
  const rows = ordered.map((t) => el("tr", {},
    el("th", { scope: "row" }, el("code", {}, t.requirement_id), names.get(t.requirement_id) || words(t.metric), el("small", {}, `${t.metric} in ${t.test_id}`)),
    el("td", {}, `${t.operator} ${num(t.threshold)}`),
    el("td", {}, num(t.baseline_value)),
    el("td", t.current_passed === false ? { class: "block" } : {}, num(t.current_value)),
    el("td", {}, t.current_passed === null ? "Unknown" : t.current_passed ? "Within limit" : "Outside limit")));
  const head = ["Requirement", "Limit", "Before", "After", "Result"].map((h) => el("th", { scope: "col" }, h));
  return panel("Requirements", el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...head)), el("tbody", {}, ...rows))));
}

function step(span) {
  const base = 10 ** Math.floor(Math.log10(span / 4));
  return [1, 2, 5, 10].map((m) => m * base).find((s) => span / s <= 5);
}

function chart(points, threshold) {
  const L = 56, R = 616, T = 22, B = 196;
  const values = points.map((p) => p.value);
  const guides = threshold ? [threshold.threshold, threshold.baseline_value].filter((v) => v !== null) : [];
  let lo = Math.min(...values, ...guides), hi = Math.max(...values, ...guides);
  if (lo === hi) { lo -= 1; hi += 1; }
  const s = step(hi - lo);
  lo = Math.floor(lo / s) * s; hi = Math.ceil(hi / s) * s;
  const t0 = points[0].t, t1 = points.at(-1).t || 1;
  const x = (t) => (t1 === t0 ? (L + R) / 2 : L + ((t - t0) / (t1 - t0)) * (R - L));
  const y = (v) => B - ((v - lo) / (hi - lo)) * (B - T);
  const over = (v) => threshold && ({ "<=": v > threshold.threshold, "<": v >= threshold.threshold, ">=": v < threshold.threshold, ">": v <= threshold.threshold })[threshold.operator];
  const unit = points[0].unit;
  const svg = el("svg", { viewBox: "0 0 640 224", role: "img", "aria-label": `${words(points[0].signal)}: from ${num(values[0])} to ${num(values.at(-1))} ${unit}${threshold ? `, limit ${num(threshold.threshold)}` : ""}` });
  for (let i = 0; i <= Math.round((hi - lo) / s); i += 1) {
    const v = lo + i * s;
    svg.append(el("line", { class: "grid", x1: L, x2: R, y1: y(v), y2: y(v) }), el("text", { x: L - 10, y: y(v) + 4, "text-anchor": "end" }, num(v)));
  }
  if (threshold) {
    const lim = y(threshold.threshold);
    svg.append(el("line", { class: "limit", x1: L, x2: R, y1: lim, y2: lim }), el("text", { class: "limit-text", x: L + 8, y: lim - 7 }, `Limit ${num(threshold.threshold)} ${unit}`));
    if (threshold.baseline_value !== null) {
      const b = y(threshold.baseline_value);
      svg.append(el("line", { class: "before", x1: L, x2: R, y1: b, y2: b }), el("text", { class: "before-text", x: R, y: b + 17, "text-anchor": "end" }, `Before the change ${num(threshold.baseline_value)} ${unit}`));
    }
  }
  svg.append(el("polyline", { class: "line", points: points.map((p) => `${x(p.t)},${y(p.value)}`).join(" ") }));
  points.forEach((p, i) => {
    const bad = over(p.value) ? " over" : "";
    const last = i === points.length - 1;
    if (points.length <= 30) svg.append(el("circle", { class: bad.trim(), cx: x(p.t), cy: y(p.value), r: 4.5 }));
    if (points.length <= 8 || last || i === 0) {
      svg.append(
        el("text", { class: `value${bad}`, x: x(p.t) + (i === 0 && !last ? 8 : 0), y: y(p.value) - 11, "text-anchor": last ? "end" : i === 0 ? "start" : "middle" }, num(p.value)),
        el("text", { x: x(p.t), y: 218, "text-anchor": "middle" }, `${num(p.t / 1000)} s`));
    }
  });
  return el("div", { class: "scroll" }, svg);
}

function signals(review) {
  const groups = new Map();
  for (const p of review.signals) {
    const key = JSON.stringify([p.test_id, p.signal]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(p);
  }
  if (!groups.size) return null;
  const list = [...groups.values()].map((points) => ({
    points: points.sort((a, b) => a.t - b.t),
    threshold: review.report.threshold_evidence.find((t) => t.test_id === points[0].test_id && t.metric === points[0].signal),
  }));
  const body = el("div");
  const draw = (i) => {
    body.replaceChildren(chart(list[i].points, list[i].threshold));
    [...tabs.children].forEach((b, n) => b.setAttribute("aria-pressed", n === i));
  };
  const tabs = el("div", { class: "tabs" }, ...list.map(({ points }, i) =>
    el("button", { type: "button", onclick: () => draw(i) }, signalName(points[0]))));
  const worst = list.findIndex((s) => s.threshold && s.threshold.current_passed === false);
  draw(Math.max(0, worst));
  return panel("Measured during the test, after the change", tabs, body);
}

function side(review) {
  const r = review.report;
  const parts = [panel("Why this decision", el("p", {}, "Fixed rules decided this. The same files always give the same result."),
    el("ul", {}, ...review.gate_reasons.map((x) => el("li", {}, x))),
    el("ul", {}, ...r.rules_triggered.map((x) => el("li", {}, el("code", {}, x)))))];
  if (review.change_description) parts.push(panel("What was changed", ...review.change_description.split(/\n\s*\n/).map((t) => el("p", {}, t))));
  if (r.recommended_next_checks.length) parts.push(panel("Tests to run next", el("ul", {}, ...r.recommended_next_checks.map((x) => el("li", {}, el("code", {}, x))))));
  parts.push(el("button", { type: "button", class: "primary", id: "export", onclick: exportReview }, "Export evidence"));
  return parts;
}

function exportReview() {
  const url = URL.createObjectURL(new Blob([JSON.stringify(shown, null, 2)], { type: "application/json" }));
  const link = el("a", { href: url, download: `avera-${shown.name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.json` });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function explanationPanel(id) {
  const result = el("p", { role: "status" });
  const button = el("button", { type: "button", onclick: async () => {
    button.disabled = true;
    result.textContent = "Bonsai is reviewing the evidence locally…";
    try {
      const data = await getJson("/api/explain", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      result.textContent = data.text;
      button.remove();
    } catch (error) {
      result.textContent = error.message;
      button.disabled = false;
      button.textContent = "Try again";
    }
  } }, "Explain");
  return panel("Local AI summary", button, result,
    el("small", {}, "Bonsai selects report facts. This summary does not affect the decision."));
}

function show({ explanation_id, ...review }, recording) {
  shown = review;
  $("policy").textContent = `Policy ${review.policy}`;
  $("main").replaceChildren(...[verdict(review), explanation_id && explanationPanel(explanation_id),
    recording && panel("Recorded AI summary", el("p", {}, recording),
      el("small", {}, "Bonsai selected these facts in a local run. The policy alone determines the result.")),
    signals(review), ...tests(review.report), requirements(review.report)].filter(Boolean));
  $("side").replaceChildren(...side(review));
}

function showError(message) {
  shown = null;
  $("main").replaceChildren(panel("This check could not be opened", el("p", { class: "error" }, message)));
  $("side").replaceChildren();
}

function mark(name) {
  for (const b of $("checks").children) b.setAttribute("aria-current", b.dataset.name === name);
}

async function open(name) {
  const mine = ++request;
  mark(name);
  try {
    if (window.samples) {
      const { review, recording } = window.samples[name];
      show(review, recording);
      return;
    }
    const review = await getJson(`/api/projects/${encodeURIComponent(name)}`);
    if (mine === request) show(review);
  } catch (error) {
    if (mine === request) showError(error.message);
  }
}

function enableUpload() {
$("open-upload").addEventListener("click", () => { $("upload-error").textContent = ""; $("upload").showModal(); });
$("close-upload").addEventListener("click", () => $("upload").close());
$("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target, button = form.querySelector("[type=submit]");
  const mine = ++request;
  button.disabled = true;
  $("upload-error").textContent = "";
  try {
    const [baseline, current] = await Promise.all([form.baseline.files[0].text(), form.current.files[0].text()]);
    const review = await getJson("/api/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ baseline, current }) });
    if (mine !== request) return;
    $("upload").close();
    form.reset();
    mark(null);
    show(review);
    $("main").focus();
  } catch (error) {
    $("upload-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

}

(async () => {
  try {
    if (!window.samples) enableUpload();
    const projects = window.samples ? Object.values(window.samples).map(({review}) => ({
      name: review.name, gate: review.gate, verdict: review.report.verdict,
    })) : await getJson("/api/projects");
    $("checks").append(...projects.map((p) => {
      const b = el("button", { type: "button", class: "check", onclick: () => open(p.name) },
        el("span", {}, title(p.name)), el("span", { class: p.gate || "block" }, p.error ? "Error" : GATE_SHORT[p.gate] || p.gate),
        el("small", {}, p.error ? "Could not be read" : sentence(p.verdict)));
      b.dataset.name = p.name;
      return b;
    }));
    if (projects.length) open((projects.find((p) => p.gate === "block") || projects[0]).name);
    else {
      $("checks").append(el("p", { class: "muted" }, "No evidence packs in this folder."));
      $("main").replaceChildren(panel("Compare two test runs", el("p", {}, "Choose Check your files and add the JUnit reports from before and after your change.")));
    }
  } catch (error) { showError(error.message); }
})();
