// Copyright IBM Corp. 2026
// SPDX-License-Identifier: Apache-2.0

// A light SQL highlighter for the editor overlay: keywords, decide(), the answer-probability macros, strings
// (a predicate the domain does not know is shown as "your own"), numbers and comments.

const KW = new Set(("select from where join using on group by order having as and or not case when then else end " +
  "limit desc asc all distinct with union left inner cast integer varchar in is null count sum avg min max " +
  "exists between like over partition").split(" "));
const PQ = new Set(["p_any", "p_none", "p_var"]);

export function highlight(sql, known = new Set()) {
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const re = /(--[^\n]*)|('(?:[^']|'')*')|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_][A-Za-z_0-9]*\b)|([\s\S])/g;
  let out = "", m, prevDecide = 0;
  while ((m = re.exec(sql))) {
    if (m[1]) out += `<span class="com">${esc(m[1])}</span>`;
    else if (m[2]) {
      const inner = m[2].slice(1, -1);
      const own = prevDecide > 0 && !known.has(inner);
      out += `<span class="str${own ? " new" : ""}">${esc(m[2])}</span>`;
      prevDecide = 0;
    } else if (m[3]) out += `<span class="num">${m[3]}</span>`;
    else if (m[4]) {
      const w = m[4], lw = w.toLowerCase();
      if (lw === "decide" || lw === "decide_raw") { out += `<span class="dc">${w}</span>`; prevDecide = 3; }
      else if (PQ.has(lw)) out += `<span class="pq">${w}</span>`;
      else if (KW.has(lw)) out += `<span class="kw">${w}</span>`;
      else out += esc(w);
      if (prevDecide && lw !== "decide" && lw !== "decide_raw") prevDecide--;
    } else out += esc(m[5]);
  }
  return out + "\n";
}
