/* CB Tracker front end. Plain JS, no build step. Reads data/*.json written by
   the scraper (GitHub Actions) and renders one bank page. */
(() => {
  "use strict";

  const BANK = document.body.dataset.bank;
  const BANKS = { fed: "Fed", ecb: "ECB", boe: "BoE" };
  const DATA = "data/";
  const state = { data: {}, news: null, alerts: null, meta: null, selected: null, colorBy: "stance", seating: "stance",
                  voterYear: "now", view: "table", newsFilter: "all", newsQuery: "", newsOutlet: "", newsLimit: 25, newsMarkets: false };

  // ------------------------------------------------------------------ helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  function el(tag, attrs = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k === "html") n.innerHTML = v; // only for HTML we generated ourselves
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }
  const SVGNS = "http://www.w3.org/2000/svg";
  function sv(tag, attrs = {}, ...kids) {
    const n = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v);
    }
    for (const kid of kids.flat()) if (kid) n.append(kid);
    return n;
  }
  const css = (name) => getComputedStyle(document.body).getPropertyValue(name).trim();
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function d(s) { if (!s) return null; const x = new Date(s.length === 10 ? s + "T12:00:00Z" : s); return isNaN(x) ? null : x; }
  function fmtDay(s, withYear = true) { const x = d(s); if (!x) return s || "–"; return `${x.getUTCDate()} ${MONTHS[x.getUTCMonth()]}${withYear ? " " + x.getUTCFullYear() : ""}`; }
  function fmtTime(s) { const x = d(s); if (!x) return ""; return x.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); }
  function ago(s) {
    const x = d(s); if (!x) return "";
    const m = Math.round((Date.now() - x.getTime()) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 36) return `${h} h ago`;
    return `${Math.round(h / 24)} days ago`;
  }
  function daysUntil(s) {
    const x = d(s); if (!x) return null;
    const now = new Date(); const t0 = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
    const t1 = Date.UTC(x.getUTCFullYear(), x.getUTCMonth(), x.getUTCDate());
    return Math.round((t1 - t0) / 86400000);
  }
  function untilText(s) { const n = daysUntil(s); if (n == null) return ""; if (n === 0) return "today"; if (n === 1) return "tomorrow"; if (n < 0) return `${-n} days ago`; return `in ${n} days`; }
  const sign = (x, digits = 0) => (x == null ? "–" : (x > 0 ? "+" : x < 0 ? "−" : "±") + Math.abs(x).toFixed(digits));
  const pct = (x) => (x == null ? "–" : `${Math.round(x)}%`);
  function rateFmt(x) { if (x == null) return "–"; return x.toFixed(x * 100 % 5 === 0 && x * 100 % 25 !== 0 ? 3 : 2) + "%"; }

  const STANCE = [
    { max: -1.25, label: "Dove", v: "--dove-2" },
    { max: -0.5, label: "Leans dove", v: "--dove-1" },
    { max: 0.5, label: "Centrist", v: "--mid", inclusive: true },
    { max: 1.25, label: "Leans hawk", v: "--hawk-1" },
    { max: 99, label: "Hawk", v: "--hawk-2" },
  ];
  function stanceBucket(s) {
    if (s == null) return null;
    for (const b of STANCE) { if (b.inclusive ? s <= b.max : s < b.max) return b; }
    return STANCE[4];
  }
  function stanceColor(s) { const b = stanceBucket(s); return b ? css(b.v) : css("--surface"); }
  function luminance(hex) {
    const m = hex.replace("#", "").match(/.{2}/g); if (!m) return 1;
    const [r, g, b] = m.map((h) => { const c = parseInt(h, 16) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  const inkOn = (hex) => (luminance(hex) > 0.36 ? "#1b1b1b" : "#ffffff");
  function memberStance(m) { return state.colorBy === "tone" ? (m.tone ? m.tone.scale : null) : m.stance; }

  // ------------------------------------------------------------------ tooltip
  const tip = el("div", { class: "tooltip", role: "status" });
  document.body.append(tip);
  function showTip(evt, build) {
    tip.replaceChildren(...[].concat(build()));
    tip.style.display = "block";
    const r = evt.target.getBoundingClientRect ? evt.target.getBoundingClientRect() : { left: evt.clientX, top: evt.clientY, width: 0 };
    const x = (evt.clientX ?? (r.left + r.width / 2)) + 14;
    const y = (evt.clientY ?? r.top) + 14;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.min(x, window.innerWidth - w - 8) + "px";
    tip.style.top = Math.min(y, window.innerHeight - h - 8) + "px";
  }
  const hideTip = () => { tip.style.display = "none"; };

  // ------------------------------------------------------------------ load
  async function getJSON(name) {
    const r = await fetch(DATA + name + "?t=" + Math.floor(Date.now() / 60000), { cache: "no-store" });
    if (!r.ok) throw new Error(name + " " + r.status);
    return r.json();
  }
  async function load() {
    const names = ["fed", "ecb", "boe"];
    const res = await Promise.allSettled([...names.map((n) => getJSON(n + ".json")), getJSON("news.json"), getJSON("alerts.json"), getJSON("meta.json")]);
    names.forEach((n, i) => { if (res[i].status === "fulfilled") state.data[n] = res[i].value; });
    state.news = res[3].status === "fulfilled" ? res[3].value : { items: {}, clusters: [] };
    state.alerts = res[4].status === "fulfilled" ? res[4].value : { alerts: [] };
    state.meta = res[5].status === "fulfilled" ? res[5].value : null;
  }

  // ------------------------------------------------------------------ top bar
  function nextPriced(b) {
    const imp = b && b.implied; if (!imp) return null;
    const today = new Date().toISOString().slice(0, 10);
    return (imp.meetings || []).find((m) => m.date >= today) || null;
  }
  function renderTopbar() {
    const tabs = $("#banktabs");
    tabs.replaceChildren(...Object.entries(BANKS).map(([k, label]) => {
      const b = state.data[k];
      const n = nextPriced(b);
      const s = n ? el("span", { class: "s" }, `${fmtDay(n.date, false)} `, el("b", { text: `${sign(n.move_bp)}bp` }), el("span", { class: "w", text: " priced" }))
        : el("span", { class: "s", text: b && b.policy ? b.policy.label || "" : "" });
      return el("a", { href: `${k}.html`, "aria-current": k === BANK ? "page" : null, title: n ? `${label}: ${sign(n.move_bp)}bp priced for ${fmtDay(n.date)}` : label },
        el("span", { class: "t", text: label }), s);
    }));
    const f = $("#freshness");
    const last = state.meta && (state.meta.run_finished || state.meta.run_started);
    const mins = last ? (Date.now() - d(last).getTime()) / 60000 : null;
    f.replaceChildren(el("span", { class: "dot-live" + (mins == null || mins > 120 ? " stale" : "") }),
      el("span", { class: "label", text: "Data updated " }), el("span", { text: last ? ago(last) : "unknown" }));
    if (last) f.title = "Last scraper run: " + fmtTime(last);
  }

  // ------------------------------------------------------------------ masthead
  function renderMasthead(b) {
    const p = b.policy || {};
    const last = p.last_decision || {};
    const n = nextPriced(b);
    const nm = p.next_meeting || {};
    const inst = { fed: "Federal Open Market Committee", ecb: "Governing Council", boe: "Monetary Policy Committee" }[BANK];
    const actionWord = { hike: "Raised", cut: "Cut", hold: "Held" }[last.action] || "–";
    $("#masthead").replaceChildren(
      el("div", {}, el("h1", { text: b.name }), el("div", { class: "inst", text: inst })),
      el("div", { class: "facts" },
        fact(p.instrument || "Policy rate", p.label || "–", ""),
        fact("Last decision", last.date ? `${actionWord}${last.move_bp ? " " + sign(last.move_bp) + "bp" : ""}` : "–",
          last.date ? `${fmtDay(last.date)}${last.tally ? ", vote " + last.tally : ""}` : ""),
        fact("Next meeting", nm.date ? fmtDay(nm.date) : "–", nm.date ? untilText(nm.date) + (nm.sep || nm.mpr ? (BANK === "fed" ? ", with dot plot" : ", with forecasts") : "") : ""),
        fact("Priced for that meeting", n ? `${sign(n.move_bp != null ? n.move_bp : n.vs_current_bp)}bp` : "–",
          n ? `${pct(n.move_prob)} odds of a ${n.direction === "cut" ? "cut" : n.direction === "hike" ? "hike" : "move"}` : "")));
    function fact(k, v, dd) { return el("div", { class: "fact" }, el("div", { class: "k", text: k }), el("div", { class: "v num", text: v }), el("div", { class: "d", text: dd })); }
  }

  // ------------------------------------------------------------------ committee
  function headOf(members) {
    const pick = { fed: /chair(man)?$/i, ecb: /^president/i, boe: /^governor/i }[BANK];
    return members.find((m) => pick.test(m.official_role || "") || pick.test(m.role || "")) || members[0];
  }
  const DISTRICT_CODE = { "New York": "NY", Boston: "BOS", Philadelphia: "PHI", Cleveland: "CLE", Richmond: "RIC", Atlanta: "ATL",
    Chicago: "CHI", "St. Louis": "STL", Minneapolis: "MIN", "Kansas City": "KC", Dallas: "DAL", "San Francisco": "SF" };
  function baseCode(m) {
    if (BANK === "fed" && m.seat === "president") return DISTRICT_CODE[m.district] || "?";
    if (BANK === "ecb" && m.seat === "ncb" && m.country) return m.country;
    const first = (m.name || "").split(/\s+/)[0] || "";
    const sur = m.surname || (m.name || "").split(/\s+/).slice(-1)[0] || "";
    return ((first[0] || "") + (sur.replace(/^(de|van|von)\s+/i, "")[0] || "")).toUpperCase();
  }
  function seatCode(m) {
    // initials that collide (Michelle Bowman, Michael Barr) take the surname's second letter
    const members = (state.data && state.data[BANK] && state.data[BANK].members) || [];
    const code = baseCode(m);
    if (members.filter((o) => baseCode(o) === code).length < 2) return code;
    const sur = (m.surname || (m.name || "").split(/\s+/).slice(-1)[0] || "").replace(/^(de|van|von)\s+/i, "");
    return code + (sur[1] || "").toLowerCase();
  }
  function shortName(m) {
    const s = m.surname || (m.name || "").split(" ").slice(-1)[0];
    return s.length > 13 ? s.slice(0, 12) + "." : s;
  }
  function labelLines(m, narrow) {
    // a long two-word surname wraps onto two lines on phones instead of being cut
    const s = m.surname || (m.name || "").split(" ").slice(-1)[0];
    if (!narrow) return [shortName(m)];
    if (s.length > 11 && s.includes(" ")) return s.split(/\s+/, 2);
    return [s.length > 12 ? s.slice(0, 11) + "." : s];
  }
  function isVoter(m) {
    if (BANK === "fed") return state.voterYear === "next" ? !!m.voter_next_year : !!m.voter;
    if (BANK === "ecb") return m.voter_next_meeting != null ? !!m.voter_next_meeting : !!m.voter;
    return true;
  }
  function seatOrder(members, head) {
    const rest = members.filter((m) => m !== head);
    if (state.seating === "stance") {
      rest.sort((a, b) => ((memberStance(a) ?? 0) - (memberStance(b) ?? 0)) || (a.name > b.name ? 1 : -1));
    } else {
      const rank = (m) => ({ board: 0, eb: 0, internal: 0, president: 1, ncb: 1, external: 1 }[m.seat] ?? 2);
      rest.sort((a, b) => rank(a) - rank(b) || (a.district === "New York" ? -1 : b.district === "New York" ? 1 : 0));
    }
    return [head, ...rest];
  }
  function ellipsePoints(rx, ry, n) {
    // equal arc-length spacing, starting at the top and moving counter-clockwise on screen (left first)
    const steps = 2000, pts = [], acc = [0];
    for (let i = 0; i <= steps; i++) {
      const t = -Math.PI / 2 - (i / steps) * 2 * Math.PI;
      pts.push([rx * Math.cos(t), ry * Math.sin(t), t]);
      if (i) acc.push(acc[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    }
    const total = acc[steps], out = [];
    for (let k = 0; k < n; k++) {
      const target = (k / n) * total;
      let j = acc.findIndex((a) => a >= target); if (j < 0) j = steps;
      out.push(pts[j]);
    }
    return out;
  }
  function rosette(cx, cy, rx, ry) {
    // engraved guilloche rosette, the banknote motif on the table
    const g = sv("g", { "aria-hidden": "true", fill: "none", stroke: css("--accent"), "stroke-width": "0.55", opacity: "0.32" });
    const curves = [[5, 3, 2.6], [7, 4, 3.1], [9, 5, 3.6]];
    curves.forEach(([R, r, dd], ci) => {
      let path = "";
      const N = 900;
      for (let i = 0; i <= N; i++) {
        const t = (i / N) * 2 * Math.PI * r;
        const x = (R - r) * Math.cos(t) + dd * Math.cos(((R - r) / r) * t);
        const y = (R - r) * Math.sin(t) - dd * Math.sin(((R - r) / r) * t);
        const sx = cx + (x / (R - r + dd)) * rx * (0.86 - ci * 0.11);
        const sy = cy + (y / (R - r + dd)) * ry * (0.86 - ci * 0.11);
        path += (i ? "L" : "M") + sx.toFixed(1) + " " + sy.toFixed(1);
      }
      g.append(sv("path", { d: path }));
    });
    for (let k = 1; k <= 3; k++) g.append(sv("ellipse", { cx, cy, rx: rx * (0.93 + k * 0.022), ry: ry * (0.93 + k * 0.022), "stroke-width": "0.5" }));
    return g;
  }
  const NARROW = window.matchMedia("(max-width: 600px)");
  NARROW.addEventListener("change", () => { const b = state.data && state.data[BANK]; if (b) renderCommittee(b); });
  function renderTable(b) {
    const members = (b.members || []).slice();
    if (!members.length) return el("div", { class: "empty", text: "No committee data yet." });
    const n = members.length;
    const narrow = NARROW.matches;
    let W, H, cx, cy, trx, tryy, seatR, ring;
    if (!narrow) {
      W = 900; H = 600; cx = W / 2; cy = H / 2 + 6;
      trx = n > 20 ? 262 : n > 12 ? 248 : 222; tryy = n > 20 ? 148 : n > 12 ? 142 : 132;
      seatR = n > 20 ? 19 : n > 12 ? 22 : 30; ring = seatR + 30;
    } else {
      // phones: a tall table, members down both sides, so names stay legible without zooming
      W = 380; cx = W / 2;
      seatR = n > 20 ? 16 : n > 12 ? 18 : 24; ring = seatR + 20;
      const longest = Math.max(...members.map((m) => labelLines(m, true).reduce((a, l) => Math.max(a, l.length), 0)));
      const room = Math.min(Math.max(longest * 6.7, 44), 84) + seatR + 12;
      trx = Math.max(W / 2 - room - 4 - ring, 48);
      tryy = n > 20 ? 318 : n > 12 ? 250 : 165;
      H = 2 * (tryy + ring) + 120; cy = H / 2 + 8;
    }
    const head = headOf(members);
    const ordered = seatOrder(members, head);
    const pos = ellipsePoints(trx + ring, tryy + ring, ordered.length);
    const svg = sv("svg", { class: "roundtable" + (narrow ? " narrow" : ""), viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": `${b.name} committee seating` });
    svg.append(sv("ellipse", { cx, cy, rx: trx, ry: tryy, fill: css("--accent-wash"), stroke: css("--rule-2"), "stroke-width": "1" }));
    svg.append(rosette(cx, cy, trx, tryy));
    const p = b.policy || {};
    const nx = nextPriced(b);
    if (!narrow) {
      svg.append(sv("text", { x: cx, y: cy - 8, "text-anchor": "middle", class: "tablecenter-big", text: p.label || "" }));
      svg.append(sv("text", { x: cx, y: cy + 18, "text-anchor": "middle", class: "tablecenter-small",
        text: p.instrument ? p.instrument : "" }));
      if (nx) svg.append(sv("text", { x: cx, y: cy + 38, "text-anchor": "middle", class: "tablecenter-small",
        text: `${fmtDay(nx.date, false)}: ${sign(nx.move_bp ?? nx.vs_current_bp)}bp priced` }));
    } else {
      // stack the centre text so it fits the narrow table
      const label = p.label || "";
      const parts = label.includes("–") ? [label.split("–")[0] + "–", label.split("–")[1]] : [label];
      const big = Math.min(30, (trx * 1.7) / (Math.max(...parts.map((x) => x.length)) * 0.56));
      let y = cy - (parts.length - 1) * big * 0.5 - 22;
      parts.forEach((t) => { svg.append(sv("text", { x: cx, y, "text-anchor": "middle", class: "tablecenter-big", style: `font-size:${big.toFixed(1)}px`, text: t })); y += big * 1.05; });
      const inst = p.instrument || "";
      const small = inst.split(/\s+/);
      const half = Math.ceil(small.length / 2);
      (inst.length <= 14 ? [inst] : [small.slice(0, half).join(" "), small.slice(half).join(" ")]).filter(Boolean).forEach((t) => {
        svg.append(sv("text", { x: cx, y: y - 4, "text-anchor": "middle", class: "tablecenter-small", text: t })); y += 15;
      });
      if (nx) {
        y += 8;
        svg.append(sv("text", { x: cx, y, "text-anchor": "middle", class: "tablecenter-small", text: fmtDay(nx.date, false) }));
        svg.append(sv("text", { x: cx, y: y + 15, "text-anchor": "middle", class: "tablecenter-small strong", text: `${sign(nx.move_bp ?? nx.vs_current_bp)}bp priced` }));
      }
    }
    ordered.forEach((m, i) => {
      const [px, py, t] = pos[i];
      const x = cx + px, y = cy + py;
      const s = memberStance(m);
      const col = stanceColor(s);
      const voter = isVoter(m);
      const g = sv("g", { class: "seat" + (state.selected === m.id ? " selected" : ""), tabindex: "0", role: "button",
        "aria-label": `${m.name}, ${m.official_role || m.role || ""}. ${stanceBucket(s) ? stanceBucket(s).label : "Not placed"}. ${voter ? "Voting" : "Not voting"}.`,
        "data-id": m.id });
      g.append(sv("circle", { class: "hit", cx: x, cy: y, r: seatR + 10 }));
      g.append(sv("circle", { class: "halo", cx: x, cy: y, r: seatR + 5, fill: "none", stroke: state.selected === m.id ? css("--ink") : "none" }));
      const isHead = m === head;
      if (voter) {
        g.append(sv("circle", { class: "disc", cx: x, cy: y, r: seatR, fill: col, stroke: css("--surface"), "stroke-width": 2 }));
      } else {
        g.append(sv("circle", { class: "disc", cx: x, cy: y, r: seatR - 2, fill: css("--surface"), stroke: s == null ? css("--rule-2") : col, "stroke-width": 4 }));
      }
      if (s == null) g.append(sv("circle", { cx: x, cy: y, r: seatR - 1, fill: "none", stroke: css("--rule-2"), "stroke-width": 1, "stroke-dasharray": "2 3" }));
      const codeColor = voter && s != null ? inkOn(col) : css("--ink");
      g.append(sv("text", { x, y: y + 4, "text-anchor": "middle", class: "seat-code", fill: codeColor, text: seatCode(m) }));
      if (isHead) g.append(sv("path", { d: `M${x - 7} ${y - seatR - 9} l3.5 -6 3.5 4 3.5 -4 3.5 6 z`, fill: css("--accent"), "aria-hidden": "true" }));
      // label outward
      const nxv = Math.cos(t), nyv = Math.sin(t);
      const topBottom = Math.abs(nxv) < (narrow ? 0.35 : 0.55);
      const extra = topBottom && i % 2 === 1 ? 13 : 0;
      const dist = seatR + 10 + extra;
      let lx = x + nxv * dist, ly = y + nyv * dist;
      let anchor = nxv < -0.3 ? "end" : nxv > 0.3 ? "start" : "middle";
      if (narrow && !topBottom) { lx = x + Math.sign(nxv) * (seatR + 7); ly = y; anchor = nxv < 0 ? "end" : "start"; }
      const lines = labelLines(m, narrow);
      if (topBottom) { ly += nyv < 0 ? -2 - (lines.length - 1) * 13 : 10; }
      else { ly += 4 - (lines.length - 1) * 6.5; }
      if (isHead) { ly -= 10; }
      const lab = sv("text", { x: lx, y: ly, "text-anchor": anchor, class: "seat-label", fill: voter ? css("--ink") : css("--ink-2") });
      lines.forEach((l, k) => lab.append(sv("tspan", { x: lx, dy: k ? 13 : 0, text: l })));
      g.append(lab);
      g.addEventListener("click", () => selectMember(m.id));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectMember(m.id); } });
      const tipFn = () => [el("div", { class: "tv", text: m.name }), el("div", { text: m.official_role || m.role || "" }),
        el("div", { class: "muted", text: `${stanceBucket(s) ? stanceBucket(s).label + " (" + sign(s, 1) + ")" : "Not placed"}${state.colorBy === "tone" ? ", auto tone" : ""}` }),
        el("div", { class: "muted", text: voter ? votingText(true) : votingText(false) })];
      g.addEventListener("pointermove", (e) => showTip(e, tipFn));
      g.addEventListener("pointerleave", hideTip);
      g.addEventListener("focus", (e) => { const r = g.getBoundingClientRect(); showTip({ clientX: r.right, clientY: r.top, target: g }, tipFn); });
      g.addEventListener("blur", hideTip);
      svg.append(g);
    });
    return svg;
  }
  function votingText(v) {
    if (BANK === "fed") return v ? (state.voterYear === "next" ? "Votes next year" : "Votes this year") : (state.voterYear === "next" ? "No vote next year" : "No vote this year");
    if (BANK === "ecb") return v ? "Votes at the next meeting" : "No vote at the next meeting (rotation)";
    return "Votes at every meeting";
  }
  function medianNote(b) {
    const voters = (b.members || []).filter(isVoter);
    const vals = voters.map((m) => memberStance(m)).filter((x) => x != null).sort((a, z) => a - z);
    if (!vals.length) return el("div", { class: "median-note", text: "" });
    const mid = vals.length % 2 ? vals[(vals.length - 1) / 2] : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2;
    const cnt = { h: vals.filter((x) => x > 0.5).length, c: vals.filter((x) => x >= -0.5 && x <= 0.5).length, dv: vals.filter((x) => x < -0.5).length };
    const who = BANK === "fed" ? (state.voterYear === "next" ? `${b.voting && b.voting.next_year} voters` : `${b.voting && b.voting.year} voters`) : BANK === "ecb" ? "voters at the next meeting" : "MPC members";
    return el("div", { class: "median-note" },
      "Median of the ", who, ": ", el("strong", { text: `${stanceBucket(mid).label} (${sign(mid, 1)})` }),
      `. ${voters.length} voting: ${cnt.h} hawk-leaning, ${cnt.c} centrist, ${cnt.dv} dove-leaning`,
      state.colorBy === "tone" ? " (auto tone)." : " (researched placement).");
  }
  function renderLegend() {
    const items = STANCE.map((s) => el("span", {}, el("span", { class: "sw", style: `background:${css(s.v)}` }), s.label));
    items.push(el("span", {}, el("span", { class: "sw hollow" }), BANK === "boe" ? "" : "Not voting"));
    items.push(el("span", { class: "faint", text: state.seating === "stance" ? "Seated from most dovish (left of the chair) to most hawkish (right)" : "Seated by role" }));
    return el("div", { class: "legend" }, ...items.filter((x) => x.textContent !== ""));
  }
  function renderCommittee(b) {
    const host = $("#committee");
    const tools = el("div", { class: "table-tools" },
      el("span", {}, el("span", { class: "seg-label", text: "Colour by" }), seg([["stance", "Researched stance"], ["tone", "Auto tone (90 days)"]], state.colorBy, (v) => { state.colorBy = v; renderCommittee(b); })),
      el("span", {}, el("span", { class: "seg-label", text: "Seating" }), seg([["stance", "By stance"], ["role", "By role"]], state.seating, (v) => { state.seating = v; renderCommittee(b); })),
      BANK === "fed" ? el("span", {}, el("span", { class: "seg-label", text: "Voters" }), seg([["now", String(b.voting && b.voting.year || "This year")], ["next", String(b.voting && b.voting.next_year || "Next year")]], state.voterYear, (v) => { state.voterYear = v; renderCommittee(b); })) : null,
      el("span", {}, el("span", { class: "seg-label", text: "View" }), seg([["table", "Table"], ["list", "List"]], state.view, (v) => { state.view = v; renderCommittee(b); })));
    const left = el("div", { class: "panel" }, tools,
      state.view === "table" ? el("div", { class: "table-wrap" }, renderTable(b)) : memberList(b),
      renderLegend(), medianNote(b));
    const right = el("aside", { class: "panel member-panel", id: "member-panel", "aria-live": "polite" });
    host.replaceChildren(el("div", { class: "committee" }, left, right));
    if (!state.selected || !(b.members || []).some((m) => m.id === state.selected)) state.selected = headOf(b.members || [])?.id;
    renderMember(b);
    renderVotesBlock(b);
  }
  function seg(opts, cur, on) {
    return el("span", { class: "seg", role: "group" }, ...opts.map(([v, label]) =>
      el("button", { type: "button", "aria-pressed": String(v === cur), onclick: () => on(v), text: label })));
  }
  function memberList(b) {
    const rows = (b.members || []).slice().sort((a, z) => (z.stance ?? -9) - (a.stance ?? -9));
    const t = el("table", { class: "mtable" },
      el("thead", {}, el("tr", {}, ...["Member", "Role", "Vote", "Researched", "Auto tone", "Term ends"].map((h, i) => el("th", { class: i >= 3 && i <= 4 ? "r" : null, text: h })))),
      el("tbody", {}, ...rows.map((m) => el("tr", { onclick: () => selectMember(m.id), style: "cursor:pointer" },
        el("td", {}, el("span", { class: "sdot", style: `background:${stanceColor(m.stance)}` }), m.name),
        el("td", { class: "muted", text: m.official_role || m.role || "" }),
        el("td", { text: isVoter(m) ? "Yes" : "No" }),
        el("td", { class: "r num", text: m.stance == null ? "–" : `${sign(m.stance, 1)}` }),
        el("td", { class: "r num", text: m.tone ? sign(m.tone.scale, 1) : "–" }),
        el("td", { class: "num", text: m.leaving ? `${fmtDay(m.leaving)} (leaving)` : (m.term_end ? fmtDay(m.term_end) : "–") })))));
    return el("div", { style: "padding: 8px 12px 0; overflow-x:auto" }, t);
  }
  function selectMember(id) {
    state.selected = id;
    const b = state.data[BANK];
    document.querySelectorAll(".seat").forEach((g) => {
      const on = g.dataset.id === id;
      g.classList.toggle("selected", on);
      const halo = g.querySelector(".halo"); if (halo) halo.setAttribute("stroke", on ? css("--ink") : "none");
    });
    renderMember(b);
    if (window.matchMedia("(max-width: 1080px)").matches) $("#member-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function toneChip(t) {
    if (t && t.off_topic) return el("span", { class: "tone faint", title: "Few monetary-policy terms, so not scored", text: "Not about rates" });
    if (!t || t.score == null) return null;
    const s = t.score * 2;
    return el("span", { class: "tone", title: `Keyword tone ${sign(t.score, 2)} (hawk ${t.hawk}, dove ${t.dove})` },
      el("i", { style: `background:${stanceColor(s)}` }), stanceBucket(s).label);
  }
  function renderMember(b) {
    const pane = $("#member-panel"); if (!pane) return;
    const pool = [...(b.members || []), ...(b.incoming || [])];
    const m = pool.find((x) => x.id === state.selected);
    if (!m) { pane.replaceChildren(el("div", { class: "pad muted", text: "Select a seat to see the member." })); return; }
    const chips = [];
    const v = isVoter(m);
    if (BANK === "fed") {
      chips.push(el("span", { class: "chip" + (m.voter ? " strong" : ""), text: m.voter ? `Votes in ${b.voting.year}` : (m.alternate ? `Alternate in ${b.voting.year}` : `No vote in ${b.voting.year}`) }));
      chips.push(el("span", { class: "chip" + (m.voter_next_year ? " strong" : ""), text: m.voter_next_year ? `Votes in ${b.voting.next_year}` : `No vote in ${b.voting.next_year}` }));
    } else if (BANK === "ecb") {
      chips.push(el("span", { class: "chip" + (v ? " strong" : ""), text: v ? "Votes at the next meeting" : "No vote at the next meeting" }));
    } else chips.push(el("span", { class: "chip strong", text: "Votes at every meeting" }));
    if (m.leaving) chips.push(el("span", { class: "chip warn", text: `Leaving ${fmtDay(m.leaving)}` }));
    if (m.starts) chips.push(el("span", { class: "chip warn", text: `Starts ${fmtDay(m.starts)}` }));
    if (m.new) chips.push(el("span", { class: "chip warn", text: "New on the official roster" }));
    const head = el("div", { class: "mp-head" },
      el("div", { class: "mp-name", text: m.name }),
      el("div", { class: "mp-role", text: [m.official_role || m.role, m.institution && !String(m.official_role || "").includes(m.institution) ? m.institution : null].filter(Boolean).join(", ") }),
      el("div", { class: "chips" }, ...chips));
    const body = el("div", { class: "mp-body" });
    // stance scale
    const sc = el("div", { class: "stance-scale", role: "img", "aria-label": `Researched stance ${m.stance == null ? "not placed" : sign(m.stance, 1)}; auto tone ${m.tone ? sign(m.tone.scale, 1) : "not available"}` },
      el("div", { class: "track" }),
      ...[-2, -1, 0, 1, 2].map((x) => el("span", { class: "tick", style: `left:${(x + 2) * 25}%`, text: x === -2 ? "Dove" : x === 2 ? "Hawk" : x === 0 ? "0" : sign(x) })));
    if (m.tone) sc.append(el("span", { class: "mk auto", style: `left:${(Math.max(-2, Math.min(2, m.tone.scale)) + 2) * 25}%` }));
    if (m.stance != null) sc.append(el("span", { class: "mk", style: `left:${(m.stance + 2) * 25}%` }));
    body.append(el("div", { class: "mp-block" },
      el("h4", { text: "Stance" }), sc,
      el("div", { class: "stance-legend" },
        el("span", { class: "k1", text: `Researched: ${m.stance == null ? "not placed" : stanceBucket(m.stance).label + " (" + sign(m.stance, 1) + ")"}` }),
        el("span", { class: "k2", text: `Auto tone: ${m.tone ? sign(m.tone.scale, 1) + " from " + m.tone.n + " item" + (m.tone.n === 1 ? "" : "s") : "no scored items yet"}` }))));
    if (m.blurb) body.append(el("div", { class: "mp-block" }, el("p", { class: "mp-blurb", text: m.blurb })));
    // term
    const kv = el("dl", { class: "kv" });
    if (m.since) kv.append(el("dt", { text: "In office since" }), el("dd", { class: "num", text: fmtDay(m.since) }));
    if (m.term_end) kv.append(el("dt", { text: m.seat === "board" ? "Board term ends" : "Term ends" }), el("dd", { class: "num", text: fmtDay(m.term_end) }));
    if (m.leadership_term_end) kv.append(el("dt", { text: "Leadership term ends" }), el("dd", { class: "num", text: fmtDay(m.leadership_term_end) }));
    if (m.leaving) kv.append(el("dt", { text: "Leaving" }), el("dd", { class: "num", text: fmtDay(m.leaving) }));
    if (!m.term_end && !m.leaving && (m.seat === "ncb")) kv.append(el("dt", { text: "Term ends" }), el("dd", { class: "faint", text: "National appointment, not published by the ECB" }));
    const tb = el("div", { class: "mp-block" }, el("h4", { text: "Term" }), kv);
    if (m.term) tb.append(el("div", { class: "meter", role: "meter", "aria-valuenow": m.term.pct, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": "Share of term served" }, el("span", { style: `width:${m.term.pct}%` })),
      el("div", { class: "faint", style: "font-size:12px", text: `${m.term.pct}% served, ${m.term.days_left > 365 ? (m.term.days_left / 365).toFixed(1) + " years" : m.term.days_left + " days"} left` }));
    if (m.seat || m.since || m.term_end) body.append(tb);
    // votes
    if (BANK === "ecb") {
      const vb = el("div", { class: "mp-block" }, el("h4", { text: "Votes at this year's policy meetings" }));
      if (m.vote_months) {
        const today = new Date().toISOString().slice(0, 10);
        const ms = ecbMeetings(state.data[BANK]);
        const nextD = (ms.find((x) => x.date >= today) || {}).date;
        vb.append(el("div", { class: "months" }, ...ms.map((x) => el("span", { class: (m.vote_months[x.month] ? "on" : "") + (x.date === nextD ? " now" : ""), title: `${fmtDay(x.date)}: ${m.vote_months[x.month] ? "votes" : "no vote"}`, text: MONTHS[x.month].slice(0, 3) }))));
      }
      vb.append(el("div", { class: "faint", style: "font-size:12px;margin-top:6px", text: "The ECB does not publish individual votes, so stance rests on public statements." }));
      body.append(vb);
    } else if (m.votes && m.votes.length) {
      const vv = m.votes.filter((x) => x.vote !== "unknown").slice(0, 10);
      body.append(el("div", { class: "mp-block" }, el("h4", { text: "Recent votes" }),
        el("div", { class: "votes-mini" }, ...vv.map((x) => el("span", { class: "vbox", title: x.detail || "" },
          el("b", { text: x.vote === "hawk" ? "▲" : x.vote === "dove" ? "▼" : x.vote === "for" ? "●" : "–", style: x.vote === "hawk" ? `color:${css("--hawk-2")}` : x.vote === "dove" ? `color:${css("--dove-2")}` : "" }),
          fmtDay(x.date, false), el("span", { text: x.vote === "for" ? "with majority" : x.vote === "hawk" ? "hawkish dissent" : x.vote === "dove" ? "dovish dissent" : "not voting", style: "font-size:9.5px" })))),
        ...vv.filter((x) => x.vote === "hawk" || x.vote === "dove").slice(0, 3).map((x) => el("div", { class: "faint", style: "font-size:12px;margin-top:4px", text: `${fmtDay(x.date)}: ${x.detail}` }))));
    }
    // speeches
    if (m.speeches && m.speeches.length) {
      body.append(el("div", { class: "mp-block" }, el("h4", { text: "Speeches and interviews" }),
        el("ul", { class: "list" }, ...m.speeches.slice(0, 6).map((s) => el("li", {},
          el("a", { href: s.url, target: "_blank", rel: "noopener", text: s.title }),
          el("span", { class: "meta" }, `${fmtDay(s.date)}, ${s.kind || "speech"} `, toneChip(s.tone)))))));
    }
    if (m.news && m.news.length) {
      body.append(el("div", { class: "mp-block" }, el("h4", { text: "In the news" }),
        el("ul", { class: "list" }, ...m.news.slice(0, 6).map((n) => el("li", {},
          el("a", { href: n.url, target: "_blank", rel: "noopener", text: n.title }),
          el("span", { class: "meta" }, `${n.source}, ${ago(n.published)} `, toneChip(n.tone)))))));
    }
    if (m.notes && m.notes.length) body.append(el("div", { class: "mp-block" }, el("h4", { text: "Notes" }), el("ul", { class: "list" }, ...m.notes.map((x) => el("li", { text: x })))));
    if (m.url) body.append(el("div", { class: "mp-block" }, el("a", { href: m.url, target: "_blank", rel: "noopener", text: "Official biography" })));
    pane.replaceChildren(head, body);
  }

  // the monetary policy meetings of this year (rotation is monthly, but only these months matter)
  function ecbMeetings(b) {
    const y = String(new Date().getUTCFullYear());
    const ds = [...(b.decisions || []).map((d) => d.date), ...(b.calendar || []).map((c) => c.date)]
      .filter((d) => d && d.startsWith(y));
    return [...new Set(ds)].sort().map((d) => ({ date: d, month: +d.slice(5, 7) - 1 }));
  }
  function renderVotesBlock(b) {
    const host = $("#votes");
    if (BANK === "ecb") {
      const rot = b.members.filter((m) => m.seat === "ncb");
      const today = new Date().toISOString().slice(0, 10);
      const ms = ecbMeetings(b);
      const nextD = (ms.find((x) => x.date >= today) || {}).date;
      const tbl = el("table", { class: "matrix" },
        el("thead", {}, el("tr", {}, el("th", { text: "NCB governor" }), ...ms.map((x) => el("th", { text: fmtDay(x.date, false), style: x.date === nextD ? `color:${css("--ink")}` : (x.date < today ? `color:${css("--ink-3")}` : "") })))),
        el("tbody", {}, ...rot.map((m) => el("tr", {},
          el("td", {}, el("button", { class: "linklike", style: "all:unset;cursor:pointer", onclick: () => selectMember(m.id), text: `${m.name} (${m.country || ""})` })),
          ...ms.map((x) => { const v = m.vote_months && m.vote_months[x.month]; return el("td", { title: `${fmtDay(x.date)}: ${v ? "votes" : "no vote"}` },
            el("span", { class: "vm " + (v ? "for" : "nv") })); })))));
      host.replaceChildren(el("div", { class: "section-head" }, el("div", {}, el("h3", { text: `Voting rotation at ${new Date().getUTCFullYear()} policy meetings` }),
        el("p", { text: "Executive Board members vote at every meeting. Governors of the five largest economies share four votes and the other sixteen share eleven. The rotation runs monthly, so only the months with a monetary policy meeting are shown (grey dot = votes at that meeting)." }))),
        el("div", { class: "panel", style: "overflow-x:auto;padding:4px 12px 10px" }, tbl),
        el("div", { class: "source-line" }, "Source: ", el("a", { href: "https://www.ecb.europa.eu/ecb/decisions/govc/html/votingrights.en.html", target: "_blank", rel: "noopener", text: "ECB, rotation of voting rights" })));
      return;
    }
    const meetings = (b.decisions || []).slice(-8);
    const rows = (b.members || []).filter((m) => (m.votes || []).some((v) => v.vote !== "nv" && v.vote !== "unknown"))
      .sort((a, z) => (z.stance ?? 0) - (a.stance ?? 0));
    const tbl = el("table", { class: "matrix" },
      el("thead", {}, el("tr", {}, el("th", { text: "Member" }), ...meetings.map((mt) => el("th", {}, fmtDay(mt.date, false), el("span", { class: "vm-lab", text: `${mt.action || ""}${mt.move_bp ? " " + sign(mt.move_bp) : ""}` }))))),
      el("tbody", {}, ...rows.map((m) => el("tr", {},
        el("td", {}, el("button", { style: "all:unset;cursor:pointer", onclick: () => selectMember(m.id), text: m.name })),
        ...meetings.map((mt) => {
          const v = (m.votes || []).find((x) => x.date === mt.date);
          const cls = v ? (v.vote === "for" ? "for" : v.vote === "hawk" ? "hawk" : v.vote === "dove" ? "dove" : "nv") : "nv";
          const label = { for: "Voted with the majority", hawk: "Hawkish dissent", dove: "Dovish dissent", nv: "Not voting" }[cls];
          return el("td", { title: `${fmtDay(mt.date)}: ${label}${v && v.detail ? " (" + v.detail + ")" : ""}` }, el("span", { class: "vm " + cls, "aria-label": label }));
        })))));
    host.replaceChildren(
      el("div", { class: "section-head" }, el("div", {}, el("h3", { text: "Vote record" }),
        el("p", { text: BANK === "fed" ? "From each FOMC statement. Diamond = dissent (red wanted tighter policy, blue looser); grey dot = with the majority; dash = not a voter." : "From the Bank's official MPC voting-history spreadsheet. Diamond = dissent (red wanted a higher rate, blue lower); grey dot = with the majority." }))),
      el("div", { class: "panel", style: "overflow-x:auto;padding:4px 12px 10px" }, tbl));
  }

  // ------------------------------------------------------------------ pricing
  function renderPricing(b) {
    const imp = b.implied;
    const host = $("#pricing-body");
    if (!imp || !imp.meetings || !imp.meetings.length) { host.replaceChildren(el("div", { class: "panel empty", text: "Market pricing will appear after the next scraper run." })); return; }
    const today = new Date().toISOString().slice(0, 10);
    const ms = imp.meetings.filter((m) => m.date >= today);
    const nx = ms[0];
    const last = ms[ms.length - 1];
    const yearEnd = ms.filter((m) => m.date.slice(0, 4) === today.slice(0, 4)).slice(-1)[0];
    const maxM = ms.reduce((a, m) => (Math.abs(m.vs_current_bp || 0) > Math.abs(a.vs_current_bp || 0) ? m : a), ms[0]);
    const kpis = el("div", { class: "kpis" },
      kpi(`Next meeting, ${fmtDay(nx.date, false)}`, `${sign(nx.move_bp, 1)}bp`, `${pct(nx.move_prob)} odds of a ${nx.direction === "hold" ? "move" : nx.direction}; implied ${nx.level?.toFixed(2)}%`),
      kpi(`By ${fmtDay(last.date)}`, `${sign(last.vs_current_bp, 0)}bp`, `implied ${last.level?.toFixed(2)}%${imp.total_bp != null ? `, about ${(Math.abs(imp.total_bp) / 25).toFixed(1)} ${imp.total_bp >= 0 ? "hikes" : "cuts"}` : ""}`),
      kpi("Peak of the path", `${maxM.level?.toFixed(2)}%`, `at ${fmtDay(maxM.date)} (${sign(maxM.vs_current_bp)}bp)`));
    function kpi(k, v, dd) { return el("div", { class: "kpi" }, el("div", { class: "k", text: k }), el("div", { class: "v num", text: v }), el("div", { class: "d", text: dd })); }
    const rows = ms.map((m, i) => el("tr", { class: i === 0 ? "next" : null },
      el("td", { text: fmtDay(m.date) }),
      el("td", { text: m.level != null ? m.level.toFixed(2) + "%" : "–" }),
      el("td", { class: (m.vs_current_bp || 0) > 0.5 ? "chg-up" : (m.vs_current_bp || 0) < -0.5 ? "chg-dn" : "", text: sign(m.vs_current_bp, 0) }),
      el("td", { text: `${sign(m.move_bp, 1)} (${pct(m.move_prob)})` }),
      el("td", {}, probBar(m))));
    const table = el("table", { class: "ptable" },
      el("thead", {}, el("tr", {}, el("th", { text: "Meeting" }), el("th", { text: "Implied rate" }), el("th", { text: "vs today, bp" }), el("th", { text: "Move at meeting (odds)" }), el("th", { text: "Odds higher / same / lower" }))),
      el("tbody", {}, ...rows));
    const left = el("div", { class: "panel" }, kpis, el("div", { style: "overflow-x:auto" }, table));
    const right = el("div", { class: "panel" },
      el("div", { class: "chart-head" }, el("h3", { text: "Implied path" }),
        seg([["level", "Level"], ["relative", "bp vs today"]], state.pathMode || "level", (v) => { state.pathMode = v; renderPricing(b); })),
      (state.pathMode || "level") === "level" ? levelChart(imp, b) : relChart(ms),
      sparkBlock(imp));
    host.replaceChildren(el("div", { class: "pricing" }, left, right),
      el("div", { class: "source-line" }, `Futures-implied, as of ${fmtDay(imp.as_of)}. Source: `,
        el("a", { href: imp.source_url, target: "_blank", rel: "noopener", text: "centralbank.watch" }), ` (${imp.license}). Compare: `,
        el("a", { href: imp.compare_url, target: "_blank", rel: "noopener", text: "rateprobability.com" }), "."));
  }
  function probBar(m) {
    const hi = m.p_higher ?? 0, eq = m.p_same ?? 0, lo = m.p_lower ?? 0;
    const bar = el("span", { class: "probbar", role: "img", "aria-label": `Higher ${pct(hi)}, same ${pct(eq)}, lower ${pct(lo)}`, title: `Higher ${pct(hi)}, same ${pct(eq)}, lower ${pct(lo)}` });
    if (hi > 0) bar.append(el("span", { class: "hi", style: `width:${hi}%` }));
    if (eq > 0) bar.append(el("span", { class: "eq", style: `width:${eq}%` }));
    if (lo > 0) bar.append(el("span", { class: "lo", style: `width:${lo}%` }));
    return el("span", {}, bar, el("span", { class: "muted", style: "font-size:11.5px;margin-left:6px", text: pct(hi) }));
  }
  function levelChart(imp, b) {
    const W = 620, H = 300, m = { l: 46, r: 64, t: 16, b: 34 };
    const P = imp.paths || {};
    const series = [];
    if (P.four_week) series.push({ key: "four_week", label: "4 weeks ago", color: css("--past-2"), pts: P.four_week });
    if (P.one_week) series.push({ key: "one_week", label: "1 week ago", color: css("--past-1"), pts: P.one_week });
    series.push({ key: "today", label: "Today", color: css("--today"), pts: P.today || [] });
    const dates = [...new Set(series.flatMap((s) => s.pts.map((p) => p.date)))].sort();
    if (!dates.length) return el("div", { class: "empty", text: "No path data." });
    const today = P.today || [];
    const vals = series.flatMap((s) => s.pts.map((p) => p.rate)).concat(today.flatMap((p) => [p.lower, p.upper].filter((x) => x != null)));
    const cur = imp.current;
    if (cur != null) vals.push(cur);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = Math.max(0.05, (hi - lo) * 0.12); lo -= pad; hi += pad;
    const X = (dt) => m.l + (dates.indexOf(dt) / Math.max(1, dates.length - 1)) * (W - m.l - m.r);
    const Y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);
    const svg = sv("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Implied policy rate path by meeting" });
    const ticks = niceTicks(lo, hi, 5);
    const grid = sv("g", { class: "grid" }), axis = sv("g", { class: "axis" });
    ticks.forEach((t) => { grid.append(sv("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) })); axis.append(sv("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", text: t.toFixed(2) })); });
    const every = Math.ceil(dates.length / 6);
    dates.forEach((dt, i) => { if (i % every === 0 || i === dates.length - 1) axis.append(sv("text", { x: X(dt), y: H - m.b + 18, "text-anchor": "middle", text: shortMonth(dt) })); });
    axis.append(sv("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    svg.append(grid, axis);
    if (cur != null) {
      svg.append(sv("line", { x1: m.l, x2: W - m.r, y1: Y(cur), y2: Y(cur), stroke: css("--ink-3"), "stroke-width": 1 }));
      svg.append(sv("text", { x: W - m.r + 6, y: Y(cur) + 4, class: "axis", fill: css("--ink-2"), "font-size": 11, text: `Now ${cur.toFixed(2)}` }));
    }
    const band = today.filter((p) => p.lower != null && p.upper != null);
    if (band.length > 1) {
      const dpath = band.map((p, i) => `${i ? "L" : "M"}${X(p.date)} ${Y(p.upper)}`).join("") + band.slice().reverse().map((p) => `L${X(p.date)} ${Y(p.lower)}`).join("") + "Z";
      svg.append(sv("path", { d: dpath, fill: css("--band"), stroke: "none" }));
    }
    series.forEach((s) => {
      const pts = s.pts.filter((p) => p.rate != null && dates.includes(p.date));
      if (!pts.length) return;
      svg.append(sv("path", { d: pts.map((p, i) => `${i ? "L" : "M"}${X(p.date)} ${Y(p.rate)}`).join(""), fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
      const lp = pts[pts.length - 1];
      if (s.key === "today") {
        svg.append(sv("circle", { cx: X(lp.date), cy: Y(lp.rate), r: 4.5, fill: s.color, stroke: css("--surface"), "stroke-width": 2 }));
        svg.append(sv("text", { x: X(lp.date) + 8, y: Y(lp.rate) + 4, fill: css("--ink"), "font-size": 11.5, "font-weight": 600, text: lp.rate.toFixed(2) + "%" }));
      }
    });
    // crosshair
    const ch = sv("line", { y1: m.t, y2: H - m.b, stroke: css("--ink-3"), "stroke-width": 1, visibility: "hidden" });
    svg.append(ch);
    const hit = sv("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" });
    hit.addEventListener("pointermove", (e) => {
      const r = svg.getBoundingClientRect();
      const px = ((e.clientX - r.left) / r.width) * W;
      const idx = Math.max(0, Math.min(dates.length - 1, Math.round(((px - m.l) / (W - m.l - m.r)) * (dates.length - 1))));
      const dt = dates[idx];
      ch.setAttribute("x1", X(dt)); ch.setAttribute("x2", X(dt)); ch.setAttribute("visibility", "visible");
      showTip(e, () => [el("div", { class: "muted", text: fmtDay(dt) }), ...series.slice().reverse().map((s) => {
        const p = s.pts.find((q) => q.date === dt);
        return el("div", { class: "tr" }, el("span", { class: "key", style: `background:${s.color}` }), el("span", { class: "tv", text: p ? p.rate.toFixed(3) + "%" : "–" }), el("span", { class: "muted", text: s.label }));
      }), (() => { const p = today.find((q) => q.date === dt); return p && p.lower != null ? el("div", { class: "muted", text: `Range ${p.lower.toFixed(2)}–${p.upper.toFixed(2)}%` }) : null; })()].filter(Boolean));
    });
    hit.addEventListener("pointerleave", () => { ch.setAttribute("visibility", "hidden"); hideTip(); });
    svg.append(hit);
    const legend = el("div", { class: "chart-legend" }, ...series.slice().reverse().map((s) => el("span", {}, el("span", { class: "ln", style: `background:${s.color}` }), s.label + (s.key !== "today" && P[s.key + "_as_of"] ? ` (${fmtDay(P[s.key + "_as_of"], false)})` : ""))),
      band.length > 1 ? el("span", {}, el("span", { class: "ln", style: `background:${css("--band")};height:8px` }), "Uncertainty band") : null);
    return el("div", {}, svg, legend);
  }
  function relChart(ms) {
    const W = 620, H = 280, m = { l: 46, r: 16, t: 22, b: 34 };
    const vals = ms.map((x) => x.vs_current_bp || 0);
    let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    const pad = Math.max(5, (hi - lo) * 0.12); hi += pad; lo -= lo < 0 ? pad : 0;
    const Y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);
    const band = (W - m.l - m.r) / ms.length;
    const bw = Math.min(24, band * 0.55);
    const svg = sv("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Basis points priced versus today, by meeting" });
    const grid = sv("g", { class: "grid" }), axis = sv("g", { class: "axis" });
    niceTicks(lo, hi, 5).forEach((t) => { grid.append(sv("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) })); axis.append(sv("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", text: String(Math.round(t)) })); });
    svg.append(grid, axis);
    svg.append(sv("line", { x1: m.l, x2: W - m.r, y1: Y(0), y2: Y(0), stroke: css("--rule-2") }));
    ms.forEach((x, i) => {
      const v = x.vs_current_bp || 0;
      const cxm = m.l + band * i + band / 2;
      const y0 = Y(0), y1 = Y(v);
      const h = Math.abs(y1 - y0);
      const r = Math.min(4, h);
      const up = v >= 0;
      const xL = cxm - bw / 2, xR = cxm + bw / 2;
      const top = up ? y1 : y0, bot = up ? y0 : y1;
      const dpath = up
        ? `M${xL} ${bot}V${top + r}Q${xL} ${top} ${xL + r} ${top}H${xR - r}Q${xR} ${top} ${xR} ${top + r}V${bot}Z`
        : `M${xL} ${top}V${bot - r}Q${xL} ${bot} ${xL + r} ${bot}H${xR - r}Q${xR} ${bot} ${xR} ${bot - r}V${top}Z`;
      const bar = sv("path", { d: dpath, fill: up ? css("--hawk-2") : css("--dove-2"), tabindex: "0" });
      const tipFn = () => [el("div", { class: "tv", text: `${sign(v, 1)}bp` }), el("div", { class: "muted", text: `${fmtDay(x.date)}, implied ${x.level?.toFixed(2)}%` })];
      bar.addEventListener("pointermove", (e) => showTip(e, tipFn));
      bar.addEventListener("pointerleave", hideTip);
      bar.addEventListener("focus", () => { const rr = bar.getBoundingClientRect(); showTip({ clientX: rr.right, clientY: rr.top }, tipFn); });
      bar.addEventListener("blur", hideTip);
      svg.append(bar);
      if (i === 0 || i === ms.length - 1) svg.append(sv("text", { x: cxm, y: up ? y1 - 6 : y1 + 14, "text-anchor": "middle", fill: css("--ink"), "font-size": 11.5, "font-weight": 600, text: sign(v, 0) }));
      if (i % Math.ceil(ms.length / 6) === 0 || i === ms.length - 1) axis.append(sv("text", { x: cxm, y: H - m.b + 18, "text-anchor": "middle", text: shortMonth(x.date) }));
    });
    return el("div", {}, svg, el("div", { class: "chart-legend" }, el("span", { text: "Cumulative basis points priced by each meeting versus the current rate." })));
  }
  function sparkBlock(imp) {
    const h = (imp.next_meeting_history || []).filter((x) => x.move_bp != null);
    if (h.length < 2) return el("div", { class: "chart-legend" }, el("span", { class: "faint", text: "Daily snapshots of next-meeting pricing are stored from the first run; the history chart appears once there are two." }));
    const W = 620, H = 70, m = { l: 46, r: 64, t: 10, b: 16 };
    const vals = h.map((x) => x.move_bp);
    const lo = Math.min(...vals, 0), hi = Math.max(...vals, 1);
    const X = (i) => m.l + (i / (h.length - 1)) * (W - m.l - m.r);
    const Y = (v) => m.t + (1 - (v - lo) / (hi - lo || 1)) * (H - m.t - m.b);
    const svg = sv("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "History of next-meeting pricing" });
    svg.append(sv("path", { d: h.map((x, i) => `${i ? "L" : "M"}${X(i)} ${Y(x.move_bp)}`).join(""), fill: "none", stroke: css("--today"), "stroke-width": 2 }));
    const lp = h[h.length - 1];
    svg.append(sv("circle", { cx: X(h.length - 1), cy: Y(lp.move_bp), r: 4, fill: css("--today"), stroke: css("--surface"), "stroke-width": 2 }));
    svg.append(sv("text", { x: X(h.length - 1) + 8, y: Y(lp.move_bp) + 4, fill: css("--ink"), "font-size": 11.5, text: `${sign(lp.move_bp, 1)}bp` }));
    svg.append(sv("text", { x: m.l - 8, y: H - 4, "text-anchor": "end", class: "axis", fill: css("--ink-2"), "font-size": 11, text: fmtDay(h[0].as_of, false) }));
    return el("div", { style: "padding:0 16px 12px" }, el("div", { class: "muted", style: "font-size:12px", text: "Move priced for the next meeting, by snapshot day" }), svg);
  }
  function niceTicks(lo, hi, n) {
    const span = hi - lo; const step0 = span / n; const mag = 10 ** Math.floor(Math.log10(step0));
    const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => span / s <= n) || mag * 10;
    const out = []; for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) out.push(+t.toFixed(6));
    return out;
  }
  function shortMonth(dt) { const x = d(dt); return x ? `${MONTHS[x.getUTCMonth()]} ${String(x.getUTCFullYear()).slice(2)}` : dt; }

  // ------------------------------------------------------------------ news
  function renderNews() {
    const host = $("#news-body");
    const N = state.news || { items: {}, clusters: [] };
    const items = N.items || {};
    let clusters = (N.clusters || []).filter((c) => c.banks.includes(BANK));
    const nMarket = clusters.filter((c) => c.flags.market).length;
    if (!state.newsMarkets) clusters = clusters.filter((c) => !c.flags.market);
    const outlets = [...new Set(clusters.flatMap((c) => c.outlets))].sort();
    const counts = { all: clusters.length, scoop: clusters.filter((c) => c.flags.scoop).length, single: clusters.filter((c) => c.flags.single).length,
      wide: clusters.filter((c) => c.flags.wide).length, official: clusters.filter((c) => c.flags.official).length };
    const f = state.newsFilter;
    if (f !== "all") clusters = clusters.filter((c) => c.flags[f]);
    if (state.newsOutlet) clusters = clusters.filter((c) => c.outlets.includes(state.newsOutlet));
    const q = state.newsQuery.trim().toLowerCase();
    if (q) clusters = clusters.filter((c) => c.items.some((id) => (items[id]?.title || "").toLowerCase().includes(q)));
    const filters = el("div", { class: "filters" },
      seg([["all", `All (${counts.all})`], ["scoop", `Scoops (${counts.scoop})`], ["single", `One outlet only (${counts.single})`], ["wide", `Widely covered (${counts.wide})`], ["official", `Official (${counts.official})`]], f,
        (v) => { state.newsFilter = v; state.newsLimit = 25; renderNews(); }),
      nMarket ? el("label", { class: "check" }, el("input", { type: "checkbox", checked: state.newsMarkets, onchange: (e) => { state.newsMarkets = e.target.checked; renderNews(); } }),
        `Market wraps (${nMarket})`) : null,
      el("select", { "aria-label": "Outlet", onchange: (e) => { state.newsOutlet = e.target.value; renderNews(); } },
        el("option", { value: "", text: "All outlets" }), ...outlets.map((o) => el("option", { value: o, selected: o === state.newsOutlet, text: o }))),
      el("input", { type: "search", placeholder: "Search headlines", value: state.newsQuery, "aria-label": "Search headlines",
        oninput: (e) => { state.newsQuery = e.target.value; clearTimeout(renderNews._t); renderNews._t = setTimeout(() => { renderNews(); const i = $("#news-body input[type=search]"); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }, 250); } }));
    const list = el("ul", { class: "stories" });
    const memberById = Object.fromEntries((state.data[BANK]?.members || []).concat(state.data[BANK]?.incoming || []).map((m) => [m.id, m]));
    clusters.slice(0, state.newsLimit).forEach((c) => {
      const lead = items[c.lead]; if (!lead) return;
      const others = c.items.map((id) => items[id]).filter((it) => it && it.id !== lead.id);
      const flags = [];
      if (c.flags.official) flags.push(el("span", { class: "flag official", text: "Official" }));
      if (c.flags.scoop) flags.push(el("span", { class: "flag scoop", text: "Scoop: sources say" }));
      if (c.flags.single) flags.push(el("span", { class: "flag single", text: `Only ${c.outlets[0]} so far` }));
      if (c.flags.wide) flags.push(el("span", { class: "flag wide", text: `${c.n_outlets} outlets` }));
      const firstNote = c.outlets.length > 1 && c.first_outlet ? el("span", { class: "faint", text: `First: ${c.first_outlet}` }) : null;
      const who = (c.members || []).map((id) => memberById[id]).filter(Boolean);
      list.append(el("li", { class: "story" },
        el("time", { datetime: lead.published, title: fmtTime(lead.published), text: ago(lead.published) }),
        el("div", {},
          el("div", { class: "h" }, el("a", { href: lead.url, target: "_blank", rel: "noopener", text: lead.title })),
          el("div", { class: "src" }, el("span", { class: "outlet", text: lead.source }), ...flags, firstNote,
            who.length ? el("span", { class: "who" }, ...who.map((m) => el("button", { type: "button", onclick: () => { selectMember(m.id); $("#committee").scrollIntoView({ behavior: "smooth" }); }, text: m.surname || m.name }))) : null),
          others.length ? el("div", { class: "also" }, "Also: ", ...others.slice(0, 8).flatMap((it, i) => [i ? ", " : "", el("a", { href: it.url, target: "_blank", rel: "noopener", title: it.title, text: it.source })])) : null)));
    });
    const panel = el("div", { class: "panel" }, list.children.length ? list : el("div", { class: "empty", text: "No stories match these filters." }));
    if (clusters.length > state.newsLimit) panel.append(el("button", { class: "more", type: "button", onclick: () => { state.newsLimit += 25; renderNews(); }, text: `Show more stories (${clusters.length - state.newsLimit} left)` }));
    const srcStatus = Object.entries(N.sources || {});
    const okSrc = srcStatus.filter(([, v]) => typeof v === "number").length;
    host.replaceChildren(filters, panel,
      el("div", { class: "source-line" }, `Headlines from ${okSrc} of ${srcStatus.length} feeds: official ${BANKS[BANK]} releases, outlet RSS feeds (FT, WSJ, CNBC, MarketWatch, investingLive, Guardian, BBC, NYT, Politico, Central Banking and others) and Bing News searches covering Reuters and Bloomberg. Stories are grouped when headlines from different outlets describe the same event. "Only … so far" marks a story from a major outlet that no other monitored outlet has carried in the 2 to 36 hours since. Market wraps, where stocks, bonds or currencies are the subject and the central bank is background, are hidden unless ticked. Updated ${ago(N.generated)}.`));
  }

  // ------------------------------------------------------------------ statement
  function renderStatement(b) {
    const host = $("#statement-body");
    const s = b.statement;
    if (!s || !s.diff) { host.replaceChildren(el("div", { class: "panel empty", text: "The statement comparison appears once two statements have been collected." })); return; }
    const name = { fed: "FOMC statement", ecb: "Monetary policy decision", boe: "Monetary Policy Summary" }[BANK];
    host.replaceChildren(el("div", { class: "panel pad" },
      el("div", { class: "redline-meta" },
        el("span", {}, el("a", { href: s.latest.url, target: "_blank", rel: "noopener", text: `${name}, ${fmtDay(s.latest.date)}` }), " compared with ",
          el("a", { href: s.previous.url, target: "_blank", rel: "noopener", text: fmtDay(s.previous.date) })),
        el("span", { text: `${s.diff.added_words} words added, ${s.diff.removed_words} removed` })),
      el("div", { class: "redline", html: s.diff.html }),
      s.latest.vote_detail ? el("p", { class: "note", text: s.latest.vote_detail }) : null));
  }

  // ------------------------------------------------------------------ projections
  function renderProjections(b) {
    const host = $("#projections-body");
    const p = b.projections;
    if (!p) { host.replaceChildren(el("div", { class: "panel empty", text: "No projections collected yet." })); return; }
    if (p.type === "sep") return host.replaceChildren(sepBlock(p, b));
    if (p.type === "ecb_staff") return host.replaceChildren(ecbProj(p));
    if (p.type === "boe_mpr") return host.replaceChildren(boeProj(p));
  }
  function sepBlock(p, b) {
    const W = 620, H = 330, m = { l: 46, r: 20, t: 16, b: 34 };
    const years = (p.dots && p.dots.years) || [];
    const levels = (p.dots && p.dots.levels) || [];
    const wrap = el("div", { class: "panel" });
    wrap.append(el("div", { class: "chart-head" }, el("h3", { text: `Dot plot, ${fmtDay(p.date)}` }), el("a", { href: p.url, target: "_blank", rel: "noopener", class: "muted", style: "font-size:12.5px", text: "Projection materials" })));
    if (years.length && levels.length) {
      const imp = b.implied;
      const mkt = {};
      if (imp) years.forEach((y) => { const last = (imp.meetings || []).filter((x) => x.date.slice(0, 4) === y).slice(-1)[0]; if (last) mkt[y] = last.level; });
      const allL = levels.map((l) => l.level).concat(Object.values(mkt));
      let lo = Math.min(...allL) - 0.25, hi = Math.max(...allL) + 0.25;
      const Y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);
      const col = (W - m.l - m.r) / years.length;
      const svg = sv("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "FOMC participants' projected policy rate" });
      const grid = sv("g", { class: "grid" }), axis = sv("g", { class: "axis" });
      niceTicks(lo, hi, 6).forEach((t) => { grid.append(sv("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) })); axis.append(sv("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", text: t.toFixed(2) })); });
      svg.append(grid, axis);
      years.forEach((y, i) => {
        const cx0 = m.l + col * i + col / 2;
        axis.append(sv("text", { x: cx0, y: H - m.b + 18, "text-anchor": "middle", text: y }));
        levels.forEach((l) => {
          const c = l.counts[i] || 0;
          for (let k = 0; k < c; k++) {
            const x = cx0 + (k - (c - 1) / 2) * 9;
            const dot = sv("circle", { cx: x, cy: Y(l.level), r: 3.8, fill: css("--ink"), stroke: css("--surface"), "stroke-width": 1.5 });
            svg.append(dot);
          }
          if (c) {
            const hit = sv("rect", { x: cx0 - col / 2 + 4, y: Y(l.level) - 6, width: col - 8, height: 12, fill: "transparent" });
            hit.addEventListener("pointermove", (e) => showTip(e, () => [el("div", { class: "tv", text: `${c} participant${c > 1 ? "s" : ""}` }), el("div", { class: "muted", text: `${y}: ${l.level.toFixed(3)}%` })]));
            hit.addEventListener("pointerleave", hideTip);
            svg.append(hit);
          }
        });
        const med = p.median && p.median.fed_funds ? p.median.fed_funds[i] : null;
        if (med != null) svg.append(sv("line", { x1: cx0 - col * 0.32, x2: cx0 + col * 0.32, y1: Y(med), y2: Y(med), stroke: css("--accent"), "stroke-width": 2 }));
        if (mkt[y] != null) {
          const mx = cx0 + col * 0.36, my = Y(mkt[y]);
          svg.append(sv("path", { d: `M${mx} ${my - 6}L${mx + 6} ${my}L${mx} ${my + 6}L${mx - 6} ${my}Z`, fill: css("--today"), stroke: css("--surface"), "stroke-width": 1.5 }));
        }
      });
      wrap.append(svg, el("div", { class: "chart-legend" },
        el("span", {}, el("span", { class: "sdot", style: `background:${css("--ink")}` }), "One participant"),
        el("span", {}, el("span", { class: "ln", style: `background:${css("--accent")}` }), "Median"),
        el("span", {}, el("span", { class: "sdot", style: `background:${css("--today")};border-radius:2px;transform:rotate(45deg)` }), "Market-implied, last meeting of the year")));
    }
    const vars = [["gdp", "Real GDP growth"], ["unemployment", "Unemployment rate"], ["pce", "PCE inflation"], ["core_pce", "Core PCE inflation"], ["fed_funds", "Fed funds rate"]];
    const yrs = p.years || [];
    const t = el("table", { class: "ftable" },
      el("thead", {}, el("tr", {}, el("th", { text: "Median" }), ...yrs.map((y) => el("th", { text: y })))),
      el("tbody", {}, ...vars.filter(([k]) => p.median && p.median[k]).map(([k, label]) => el("tr", {}, el("td", { text: label }),
        ...yrs.map((y, i) => {
          const v = p.median[k][i]; const pv = p.prev_median && p.prev_median[k] ? p.prev_median[k][i] : null;
          return el("td", {}, v == null ? "–" : v.toFixed(1), pv != null && v != null ? el("span", { class: "delta", text: `prev ${pv.toFixed(1)}` }) : null);
        })))));
    wrap.append(el("div", { style: "padding:4px 16px 14px;overflow-x:auto" }, t, el("div", { class: "source-line", text: p.prev_label ? `"prev" = ${p.prev_label}.` : "" })));
    return wrap;
  }
  function ecbProj(p) {
    const cols = p.columns || [];
    const rows = p.rows || [];
    const t = el("table", { class: "ftable" },
      el("thead", {}, el("tr", {}, el("th", { text: "" }), el("th", { text: "Year" }), ...cols.map((c) => el("th", { text: c })))),
      el("tbody", {}, ...rows.map((r) => el("tr", {}, el("td", { text: r.variable || "" }), el("td", { text: r.year }),
        ...cols.map((c, i) => el("td", { text: r.values[i] == null ? "–" : r.values[i].toFixed(1) }))))));
    return el("div", { class: "panel" },
      el("div", { class: "chart-head" }, el("h3", { text: p.title || "Staff projections" }), el("a", { href: p.url, target: "_blank", rel: "noopener", class: "muted", style: "font-size:12.5px", text: "Full report" })),
      el("div", { style: "padding:6px 16px 14px;overflow-x:auto" }, t, el("div", { class: "source-line", text: "Annual percentage changes. Columns follow the report's own layout: the previous round's baseline, then the current baseline and any scenarios." })));
  }
  function boeProj(p) {
    const cols = p.columns || [];
    const t = el("table", { class: "ftable" },
      el("thead", {}, el("tr", {}, el("th", { text: "Central projection" }), ...cols.map((c) => el("th", { text: c })))),
      el("tbody", {}, ...(p.rows || []).map((r) => el("tr", {}, el("td", { text: r.variable }),
        ...cols.map((c, i) => el("td", {}, r.values[i] == null ? "–" : r.values[i].toFixed(1),
          r.previous && r.previous[i] != null ? el("span", { class: "delta", text: `prev ${r.previous[i].toFixed(1)}` }) : null))))));
    return el("div", { class: "panel" },
      el("div", { class: "chart-head" }, el("h3", { text: p.title || "Monetary Policy Report" }), el("a", { href: p.url, target: "_blank", rel: "noopener", class: "muted", style: "font-size:12.5px", text: "Full report" })),
      el("div", { style: "padding:6px 16px 14px;overflow-x:auto" }, t, el("div", { class: "source-line", text: (p.caption || "") + " Previous Report's figures shown below each value." })));
  }

  // ------------------------------------------------------------------ decisions, changes, alerts
  function renderHistory(b) {
    const dec = (b.decisions || []).slice(-10).reverse();
    const actWord = { hike: "Hike", cut: "Cut", hold: "Hold" };
    const icon = { hike: "▲", cut: "▼", hold: "●" };
    const list = el("ul", { class: "timeline" }, ...dec.map((x) => el("li", {},
      el("time", { text: fmtDay(x.date) }),
      el("div", {},
        el("span", { class: "act " + (x.action || "hold") }, el("i", { text: icon[x.action] || "●" }), `${actWord[x.action] || "–"}${x.move_bp ? " " + sign(x.move_bp) + "bp" : ""}`),
        el("span", { class: "muted", text: ` ${x.action === "hold" ? "at" : "to"} ${x.range ? x.range[0].toFixed(2) + "–" + x.range[1].toFixed(2) + "%" : x.dfr != null ? x.dfr.toFixed(2) + "% (deposit rate)" : x.rate != null ? x.rate.toFixed(2) + "%" : ""}${x.tally ? ", vote " + x.tally : ""}` }),
        x.dissents && x.dissents.length ? el("div", { class: "faint", style: "font-size:12.5px", text: "Dissent: " + x.dissents.map((dd) => `${dd.name} (${dd.direction === "hawk" ? "tighter" : dd.direction === "dove" ? "looser" : "other"})`).join(", ") }) : null,
        x.url ? el("div", {}, el("a", { href: x.url, target: "_blank", rel: "noopener", class: "muted", style: "font-size:12.5px", text: "Statement" })) : null))));
    $("#decisions-body").replaceChildren(el("div", { class: "panel pad" }, dec.length ? list : el("div", { class: "muted", text: "No decisions collected yet." })));

    // changes ahead: curated + computed
    const ch = (b.changes || []).map((c) => ({ ...c }));
    (b.members || []).forEach((m) => {
      const end = m.leaving || m.term_end;
      if (!end) return;
      const n = daysUntil(end);
      if (n != null && n >= 0 && n <= 400 && !ch.some((c) => c.text.includes(m.surname || m.name))) ch.push({ date: end, type: "term", text: `${m.name}: ${m.leaving ? "leaves" : "term ends"}` });
    });
    (b.incoming || []).forEach((i) => { if (!ch.some((c) => c.text.includes(i.surname))) ch.push({ date: i.starts || "pending", type: "appointment", text: `${i.name} (${i.role})` }); });
    const dated = ch.filter((c) => /^\d{4}-\d{2}-\d{2}$/.test(c.date)).filter((c) => daysUntil(c.date) >= -1).sort((a, z) => a.date.localeCompare(z.date));
    const undated = ch.filter((c) => !/^\d{4}-\d{2}-\d{2}$/.test(c.date));
    const tl = el("ul", { class: "timeline" }, ...dated.map((c) => el("li", {}, el("time", { text: fmtDay(c.date) }), el("div", { text: c.text }))),
      ...undated.map((c) => el("li", {}, el("time", { text: c.date === "monthly" ? "Monthly" : "Pending" }), el("div", { text: c.text }))));
    const inc = (b.incoming || []).length ? el("div", { class: "mp-block" }, el("h4", { text: "Nominated, not yet in office" }),
      el("ul", { class: "list" }, ...b.incoming.map((i) => el("li", {}, el("button", { style: "all:unset;cursor:pointer;font-weight:600", onclick: () => { selectMember(i.id); $("#committee").scrollIntoView({ behavior: "smooth" }); }, text: i.name }),
        el("span", { class: "meta", text: `${i.role}${i.starts ? ", from " + fmtDay(i.starts) : ""}` }))))) : null;
    $("#changes-body").replaceChildren(el("div", { class: "panel pad" }, tl, inc,
      b.departed && b.departed.length ? el("p", { class: "note", text: "No longer on the official roster: " + b.departed.map((x) => x.name).join(", ") }) : null));

    // alerts
    const al = (state.alerts && state.alerts.alerts || []).filter((a) => a.bank === BANK).slice(0, 10);
    const chans = (state.alerts && state.alerts.channels) || {};
    $("#alerts-body").replaceChildren(el("div", { class: "panel pad" },
      al.length ? el("ul", { class: "timeline alerts" }, ...al.map((a) => el("li", {}, el("time", { title: fmtTime(a.time), text: ago(a.time) }),
        el("div", {}, a.url ? el("a", { href: a.url, target: "_blank", rel: "noopener", text: a.title }) : el("span", { text: a.title }), el("div", { class: "faint", style: "font-size:12.5px", text: a.body || "" })))))
        : el("p", { class: "note", text: "No alerts for this bank yet. Alerts fire on 'sources say' scoops, a move of 7bp or more in next-meeting pricing, a new rate decision, and any change to the committee roster." }),
      el("p", { class: "note" }, `Phone push: ${chans.ntfy ? "on" : "off"}. Email: ${chans.email ? "on" : "off"}.`, !chans.ntfy || !chans.email ? " Setup steps are in the repository README." : "")));
  }

  function renderFooter(b) {
    const mods = (state.meta && state.meta.modules) || {};
    $("#footer").replaceChildren(
      el("div", {}, "Sources: official sites of the ", el("a", { href: "https://www.federalreserve.gov/monetarypolicy/fomc.htm", target: "_blank", rel: "noopener", text: "Federal Reserve" }), ", ",
        el("a", { href: "https://www.ecb.europa.eu/ecb/decisions/govc/html/index.en.html", target: "_blank", rel: "noopener", text: "ECB" }), " and ",
        el("a", { href: "https://www.bankofengland.co.uk/about/people/monetary-policy-committee", target: "_blank", rel: "noopener", text: "Bank of England" }),
        "; market pricing from ", el("a", { href: "https://centralbank.watch", target: "_blank", rel: "noopener", text: "centralbank.watch" }), " (CC BY 4.0); headlines link to their publishers. ",
        `Researched stance placements as of ${fmtDay(b.curated_asof)}; votes, rosters, terms, speeches and news refresh automatically. Not investment advice.`),
      el("div", { class: "status-grid" }, ...Object.entries(mods).map(([k, v]) => el("span", { class: v.ok ? "" : "bad", title: v.error || "", text: `${k}${v.ok ? "" : ": error"}` }))));
  }

  // ------------------------------------------------------------------ boot
  async function boot() {
    try { await load(); } catch (e) { console.error(e); }
    const b = state.data[BANK];
    renderTopbar();
    if (!b) { $("#masthead").replaceChildren(el("div", { class: "empty", text: "No data yet. The first scraper run on GitHub Actions creates it; reload in a few minutes." })); return; }
    document.title = `${b.name} | CB Tracker`;
    renderMasthead(b);
    renderCommittee(b);
    renderPricing(b);
    renderNews();
    renderStatement(b);
    renderProjections(b);
    renderHistory(b);
    renderFooter(b);
  }
  boot();
  // refresh data every 10 minutes without losing the reader's place
  setInterval(async () => {
    try { await load(); } catch (e) { return; }
    const b = state.data[BANK]; if (!b) return;
    renderTopbar(); renderMasthead(b); renderPricing(b); renderNews(); renderHistory(b); renderFooter(b);
    renderMember(b);
  }, 10 * 60 * 1000);
  window.addEventListener("resize", hideTip);
  document.addEventListener("scroll", hideTip, { passive: true });
})();
