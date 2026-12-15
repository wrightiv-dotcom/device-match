// Simulated agent demo: a browser copy of the Flask controller with the three
// deterministic agents (catalog.py, agents.py SimulatedAgents, controller.py).
// Used when the Flask server is not reachable, e.g. a static preview or a
// classroom network failure. Results are labeled as a simulated agent demo.
(function () {
  const SEEDED_FAULTS = ["unsupported_weight", "fabricated_id", "over_budget", "duplicate", "missing_tradeoff"];

  function make(catalog, rules) {
    const PRODUCTS = Object.fromEntries(catalog.products.map(p => [p.id, p]));
    const LIMITS = rules.limits;
    const cats = rules.categories;
    const useLabel = n => cats[n.category].uses[n.use].label;
    const documented = (p, f) => p.specs[f] !== undefined && p.specs[f] !== null;
    const money = v => "$" + Math.round(v).toLocaleString("en-US");

    function featureOk(p, f) {
      const v = p.specs[f.field];
      if (v === undefined || v === null) return false;
      if (f.op === ">=") return v >= f.value;
      if (f.op === "<") return v < f.value;
      return v === f.value;
    }

    function eligible(n) {
      const feats = n.must_haves.map(k => cats[n.category].features[k]);
      return catalog.products.filter(p => p.category === n.category && p.price_usd <= n.budget &&
        feats.every(f => featureOk(p, f)));
    }

    function explainNoMatch(n) {
      const cat = cats[n.category];
      const inCat = catalog.products.filter(p => p.category === n.category);
      const out = [];
      const under = inCat.filter(p => p.price_usd <= n.budget);
      const cheapest = Math.min(...inCat.map(p => p.price_usd));
      if (!under.length) out.push(`No ${cat.label.toLowerCase()} in the catalog cost ${money(n.budget)} or less (the lowest recorded price is ${money(cheapest)}).`);
      for (const k of n.must_haves) {
        const c = eligible({ ...n, must_haves: n.must_haves.filter(x => x !== k) }).length;
        if (c) out.push(`Removing “${cat.features[k].label}” would give ${c} option${c !== 1 ? "s" : ""}.`);
      }
      const c = eligible({ ...n, budget: 10000 }).length;
      if (under.length && c) out.push(`A higher budget would give ${c} option${c !== 1 ? "s" : ""} with all your must-haves.`);
      if (!out.length) out.push("No single change finds a match. Try fewer must-haves and a higher budget.");
      return out;
    }

    function norm(values, lowerBetter) {
      const nums = values.filter(v => v !== null);
      const lo = nums.length ? Math.min(...nums) : 0, hi = nums.length ? Math.max(...nums) : 0;
      return values.map(v => v === null ? 0 : hi === lo ? 1 : (lowerBetter ? 1 - (v - lo) / (hi - lo) : (v - lo) / (hi - lo)));
    }

    function score(products, n) {
      const weights = cats[n.category].uses[n.use].weights;
      const out = Object.fromEntries(products.map(p => [p.id, { total: 0, parts: {} }]));
      for (const [field, w] of Object.entries(weights)) {
        const raw = products.map(p => { const v = p.specs[field]; return v === undefined || v === null ? null : v === true ? 1 : v === false ? 0 : Number(v); });
        norm(raw, rules.fields[field].better === "lower").forEach((x, i) => {
          out[products[i].id].total += w * x; out[products[i].id].parts[field] = w * x;
        });
      }
      norm(products.map(p => p.price_usd), true).forEach((x, i) => { out[products[i].id].total += rules.price_weight * x; });
      for (const k in out) out[k].total = Math.round(out[k].total * 1e4) / 1e4;
      return out;
    }

    function rank(products, n) {
      const s = score(products, n);
      return [...products].sort((a, b) => (s[b.id].total - s[a.id].total) || (a.price_usd - b.price_usd) || (a.id < b.id ? -1 : 1));
    }

    function fmtValue(field, v) {
      if (field === "storage_gb" && v >= 1024) return { v: (v / 1024) + " TB", tb: true };
      return { v, tb: false };
    }
    function specText(field, v) {
      if (v === true) return "yes"; if (v === false) return "no";
      const { v: x } = fmtValue(field, v); const u = rules.fields[field].unit;
      return typeof x === "string" || !u ? String(x) : `${x} ${u}`;
    }
    function phrase(field, value, good) {
      const { v, tb } = fmtValue(field, value);
      let t = rules.fields[field][good ? "good" : "bad"].replace("{v}", String(v));
      if (tb) t = t.replace(`${v} GB`, v);
      return t;
    }

    const SINGULAR = { laptops: "laptop", tablets: "tablet", headphones: "pair of headphones" };
    const lowerFirst = t => t ? t[0].toLowerCase() + t.slice(1) : t;
    function assistantMessage(n, items, kind, reasons) {
      const use = useLabel(n).toLowerCase(), thing = SINGULAR[n.category], budget = money(n.budget);
      if (kind === "no_match") return `I couldn't find a ${thing} under ${budget} with everything you asked for. ${(reasons || [""])[0]} Want to adjust your needs and try again?`.trim();
      if (!items.length) return "";
      const top = PRODUCTS[items[0].id], others = items.slice(1).map(i => PRODUCTS[i.id].name);
      let msg;
      if (kind === "fallback") {
        msg = `My helpers couldn't agree on a fully reviewed answer, so here are the closest matches straight from the catalog. The ${top.name} at ${money(top.price_usd)} fits your budget and must-haves.`;
      } else {
        const reason = (items[0].reason || "").replace(/\.$/, "");
        const why = /^fits /i.test(reason) && reason.includes(": ") ? "What makes it a good fit: " + reason.split(": ").slice(1).join(": ") + "." : reason + ".";
        msg = `For ${use}, I'd go with the ${top.name} at ${money(top.price_usd)}. ${why} The catch: ${lowerFirst((items[0].tradeoff || "").replace(/\.$/, ""))}.`;
      }
      if (others.length) msg += (others.length === 2 ? ` The ${others[0]} and the ${others[1]} are also worth a look.` : ` The ${others[0]} is also worth a look.`) + " Tap Compare to see them side by side.";
      else if (kind !== "fallback") msg += ` It's the only ${thing} in our catalog that meets all your needs.`;
      return msg;
    }

    // ---- agents -----------------------------------------------------------
    const agents = {
      mode: "simulated",
      finder(n, records, issues) {
        const bad = new Set(issues.filter(i => ["UNKNOWN_ID", "INELIGIBLE_ID", "OVER_BUDGET"].includes(i.code)).map(i => i.id));
        const needFields = [...new Set(issues.filter(i => ["MISSING_EVIDENCE", "UNSUPPORTED_CLAIM"].includes(i.code) && i.field).map(i => i.field))];
        let ranked = rank(records.filter(p => !bad.has(p.id)), n);
        if (needFields.length) {
          const ok = p => needFields.every(f => documented(p, f)) ? 0 : 1;
          ranked = ranked.map((p, i) => [p, i]).sort((a, b) => ok(a[0]) - ok(b[0]) || a[1] - b[1]).map(x => x[0]);
        }
        const picked = ranked.slice(0, LIMITS.max_candidates);
        let note = `Picked ${picked.length} of ${records.length} eligible devices by fit for ${useLabel(n).toLowerCase()}`;
        if (needFields.length) note += `, preferring documented ${needFields.sort().join(", ")}`;
        return { candidate_ids: picked.map(p => p.id), notes: note + "." };
      },
      recommender(n, records, issues, seedFault) {
        const k = Math.min(LIMITS.max_results, records.length);
        const s = score(records, n);
        const items = rank(records, n).slice(0, k).map(p => item(p, records, s, n));
        let draft = { items, top_pick: items.length ? items[0].id : null,
          summary: `Ranked ${items.length} option(s) for ${useLabel(n).toLowerCase()} under ${money(n.budget)}.`,
          message: assistantMessage(n, items, "approved") };
        if (seedFault) draft = injectFault(draft, seedFault, n);
        return draft;
      },
      reviewer(n, draft, records, flags) {
        const issues = [...flags];
        for (const it of draft.items || []) {
          const p = records[it.id];
          if (!p) continue;
          if ((it.reason || "").trim().split(/\s+/).filter(Boolean).length < 4 && !issues.some(i => i.code === "MISSING_REASON" && i.id === p.id))
            issues.push({ code: "WEAK_REASON", id: p.id, field: null, message: "Reason is too short to explain the fit.", suggestion: "Name the specs that match the shopper's use." });
        }
        const verdict = issues.length ? "revise" : "approve";
        return { verdict, issues, summary: verdict === "approve" ? "Draft matches the request and records." : `Found ${issues.length} issue(s); sending back for revision.` };
      }
    };

    function item(p, records, s, n) {
      const parts = s[p.id].parts;
      const good = Object.entries(parts).sort((a, b) => b[1] - a[1])
        .filter(([f, c]) => c >= 0.5 * cats[n.category].uses[n.use].weights[f] && c > 0 && documented(p, f) && p.specs[f] !== false).slice(0, 2).map(([f]) => f);
      const words = good.map(f => phrase(f, p.specs[f], true));
      const reason = words.length ? `Fits ${useLabel(n).toLowerCase()}: ${words.join(" and ")}.` : `Fits your ${money(n.budget)} budget at ${money(p.price_usd)}.`;
      const [tf, tt] = tradeoff(p, records, n);
      return { id: p.id, reason, tradeoff: tt, evidence: [...new Set([...good, tf, "price_usd"])].sort() };
    }

    function tradeoff(p, records, n) {
      let worst = null, worstPos = 2;
      for (const field of cats[n.category].spec_order) {
        const better = rules.fields[field].better, v = p.specs[field];
        if (v === undefined || v === null || better === "none") continue;
        let pos;
        if (better === "true") pos = v ? 1 : 0;
        else {
          const vals = records.map(r => r.specs[field]).filter(x => x !== undefined && x !== null);
          const lo = Math.min(...vals), hi = Math.max(...vals);
          if (hi === lo) continue;
          const x = (v - lo) / (hi - lo);
          pos = better === "lower" ? 1 - x : x;
        }
        if (pos < worstPos && pos < 0.5) { worst = field; worstPos = pos; }
      }
      if (worst) { const t = phrase(worst, p.specs[worst], false); return [worst, t[0].toUpperCase() + t.slice(1) + "."]; }
      return ["price_usd", `At ${money(p.price_usd)} it uses ${Math.round(100 * p.price_usd / n.budget)}% of your budget.`];
    }

    function injectFault(draft, fault, n) {
      draft = JSON.parse(JSON.stringify(draft));
      const items = draft.items;
      if (!items.length) return draft;
      const first = items[0], prefix = first.id.split("-")[0];
      if (fault === "unsupported_weight") {
        const wf = n.category === "headphones" ? "weight_g" : "weight_lb";
        const target = items.find(it => !documented(PRODUCTS[it.id], wf));
        if (!target) {
          first.tradeoff = "Includes a two-year warranty but no carrying case.";
          first.evidence = [...new Set([...first.evidence, "warranty_years"])].sort();
        } else {
          target.tradeoff = "Light enough to carry all day at about 3 lb.";
          target.evidence = [...new Set([...target.evidence, wf])].sort();
        }
      } else if (fault === "fabricated_id") {
        items[items.length - 1] = { ...items[items.length - 1], id: `${prefix}-999` };
      } else if (fault === "over_budget") {
        const pricey = catalog.products.filter(p => p.category === n.category && p.price_usd > n.budget);
        items[items.length - 1] = { ...items[items.length - 1], id: pricey.length ? pricey[0].id : `${prefix}-999` };
      } else if (fault === "duplicate") {
        if (items.length > 1) items[items.length - 1] = { ...items[0] }; else items.push({ ...items[0] });
      } else if (fault === "missing_tradeoff") {
        first.tradeoff = "";
      }
      draft.top_pick = items[0].id;
      draft.seeded_fault = fault;
      return draft;
    }

    // ---- controller ---------------------------------------------------------
    function serverChecks(draft, n, allowed) {
      const flags = [], items = draft.items || [], seen = new Set();
      const expected = Math.min(LIMITS.max_results, allowed.size);
      const flag = (code, id, field, message, suggestion) => flags.push({ code, id, field, message, suggestion });
      if (items.length > LIMITS.max_results) flag("TOO_MANY", null, null, `Draft lists ${items.length} items; the limit is 3.`, "Keep the three best matches.");
      if (items.length < expected) flag("TOO_FEW", null, null, `Draft lists ${items.length} items but ${expected} eligible options exist.`, `Return ${expected} options.`);
      for (const it of items) {
        const p = PRODUCTS[it.id];
        if (!p) { flag("UNKNOWN_ID", it.id, null, `${it.id} is not in the catalog.`, "Replace it with an eligible catalog ID."); continue; }
        if (!allowed.has(it.id)) {
          const over = p.price_usd > n.budget;
          flag(over ? "OVER_BUDGET" : "INELIGIBLE_ID", it.id, over ? "price_usd" : null,
            `${p.name} is not eligible for this request` + (over ? ` (${money(p.price_usd)} is over the ${money(n.budget)} budget).` : "."),
            "Replace it with an eligible catalog ID.");
          continue;
        }
        if (seen.has(it.id)) flag("DUPLICATE", it.id, null, `${p.name} appears more than once.`, "Use a different eligible device for the repeated card.");
        seen.add(it.id);
        if (!(it.reason || "").trim()) flag("MISSING_REASON", it.id, null, "Card has no reason.", "Explain the fit in one sentence.");
        if (!(it.tradeoff || "").trim()) flag("MISSING_TRADEOFF", it.id, null, "Card has no trade-off.", "Name one honest downside.");
        for (const f of it.evidence || []) {
          if (f === "price_usd" || f === "price_date") continue;
          if (!documented(p, f)) {
            const label = (rules.fields[f] || { label: f }).label.toLowerCase();
            flag("MISSING_EVIDENCE", it.id, f, `The draft cites ${label} for ${p.name}, but the catalog does not record it.`, `Remove the ${label} claim or choose a device that documents it.`);
          }
        }
        if (!(it.evidence || []).length) flag("MISSING_EVIDENCE", it.id, null, "Card lists no evidence fields.", "Cite the spec fields the reason relies on.");
      }
      const msg = draft.message || "";
      if (msg) {
        const inDraft = new Set(items.map(i => i.id));
        for (const p of catalog.products)
          if (p.category === n.category && !inDraft.has(p.id) && msg.includes(p.name))
            flag("UNSUPPORTED_CLAIM", p.id, "message", `The chat message mentions ${p.name}, which is not one of the picks.`, "Only talk about the recommended devices.");
      }
      if (items.length && draft.top_pick !== items[0].id) flag("TOP_PICK_INVALID", draft.top_pick, null, "Top pick is not the first card.", "Make the top pick the first ranked item.");
      return flags;
    }

    function fallbackResults(n, pool) {
      const weights = Object.keys(cats[n.category].uses[n.use].weights);
      return rank(pool, n).slice(0, LIMITS.max_results).map(p => {
        const facts = weights.filter(f => documented(p, f)).slice(0, 2).map(f => `${rules.fields[f].label}: ${specText(f, p.specs[f])}`);
        return { id: p.id,
          reason: facts.length ? `Matches your category, budget, and must-haves. Catalog lists ${facts.join("; ")}.` : "Matches your category, budget, and must-haves.",
          tradeoff: "Basic match: not reviewed by the AI helpers.",
          evidence: [...new Set([...weights.filter(f => documented(p, f)), "price_usd"])].sort() };
      });
    }

    function cards(items) {
      return items.map((it, i) => ({ ...PRODUCTS[it.id], rank: i + 1, reason: it.reason, tradeoff: it.tradeoff, evidence: it.evidence || [] }));
    }

    function run(n, opts = {}) {
      const t0 = performance.now();
      const st = { round: 0, calls: 0, trace: [], issues: [], seen: new Set() };
      const pool = eligible(n), allowed = new Set(pool.map(p => p.id));
      const onePass = !!opts.one_pass, seed = opts.seed_fault || null;
      const finish = (status, items, review_status, notice, extra, message) => ({
        assistant_message: (message || "").trim() || assistantMessage(n, items, status === "approved" ? "approved" : status === "fallback" ? "fallback" : "no_match", (extra || {}).no_match_reasons),
        mode: onePass ? "one_pass" : "simulated", needs: n, catalog_version: catalog.version, seeded_fault: seed,
        status, results: cards(items), top_pick_id: items.length ? items[0].id : null,
        rounds: st.round, calls: st.calls, tokens: 0, elapsed_ms: Math.round(performance.now() - t0),
        review_status, review_codes: [...st.seen].sort(),
        trace: st.trace, notice: notice || null, eligible_count: pool.length, ...(extra || {})
      });
      if (!pool.length) {
        st.trace.push({ agent: "Controller", round: 0, summary: "No eligible devices. Stopped before any model call." });
        return finish("no_match", [], "not run", null, { no_match_reasons: explainNoMatch(n) });
      }
      st.trace.push({ agent: "Controller", round: 0, summary: `${pool.length} device(s) pass the category, budget, and must-have filters.` });
      const call = (fn, ...a) => {
        if (st.calls >= LIMITS.max_calls) throw new Error("call limit");
        st.calls++;
        return fn(...a);
      };
      const maxRounds = onePass ? 1 : LIMITS.max_rounds;
      while (st.round < maxRounds) {
        const r = ++st.round, issues = st.issues;
        const found = call(agents.finder, n, pool, issues);
        let ids = [...new Set(found.candidate_ids || [])].filter(i => allowed.has(i));
        if (!ids.length) ids = rank(pool, n).slice(0, LIMITS.max_candidates).map(p => p.id);
        const need = Math.min(LIMITS.max_results, pool.length);
        if (ids.length < need) ids = ids.concat(rank(pool, n).map(p => p.id).filter(i => !ids.includes(i)).slice(0, need - ids.length));
        st.trace.push({ agent: "Finder", round: r, summary: found.notes || "", candidate_ids: ids });

        const draft = call(agents.recommender, n, ids.map(i => PRODUCTS[i]), issues, r === 1 ? seed : null);
        st.trace.push({ agent: "Recommender", round: r, summary: draft.summary || "", draft_ids: draft.items.map(i => i.id), seeded_fault: draft.seeded_fault || null });

        const flags = serverChecks(draft, n, allowed);
        if (onePass) {
          st.issues = flags; flags.forEach(i => st.seen.add(i.code));
          st.trace.push({ agent: "Server checks", round: r, summary: flags.length ? `${flags.length} problem(s) found.` : "Passed.", issues: flags });
          if (!flags.length) return finish("approved", draft.items, "server checks only", null, null, draft.message);
          return finish("fallback", fallbackResults(n, pool), "server checks failed", "One-pass draft failed server checks. Showing basic matches from verified catalog fields.");
        }
        const records = Object.fromEntries(draft.items.filter(i => PRODUCTS[i.id]).map(i => [i.id, PRODUCTS[i.id]]));
        const review = call(agents.reviewer, n, draft, records, flags);
        const SERVER_CODES = ["UNKNOWN_ID", "INELIGIBLE_ID", "OVER_BUDGET", "DUPLICATE", "MISSING_REASON", "MISSING_TRADEOFF", "TOO_MANY", "TOO_FEW", "TOP_PICK_INVALID"];
        const draftIds = new Set(draft.items.map(i => i.id));
        let iss = (review.issues || []).filter(i => !SERVER_CODES.includes(i.code) && (i.id == null || draftIds.has(i.id)));
        const keys = new Set(iss.map(i => `${i.code}|${i.id}|${i.field}`));
        iss = iss.concat(flags.filter(f => !keys.has(`${f.code}|${f.id}|${f.field}`)));
        st.issues = iss; iss.forEach(i => st.seen.add(i.code));
        const approved = !flags.length && !iss.length;
        const advisoryOnly = !flags.length && iss.length && iss.every(i => i.code === "WEAK_REASON");
        const verdict = approved ? "approve" : (advisoryOnly && r >= maxRounds ? "approve_notes" : "revise");
        st.trace.push({ agent: "Reviewer", round: r, summary: review.summary || "", verdict, issues: iss });
        if (approved) return finish("approved", draft.items, r === 1 ? "approved" : "approved after revision", null, null, draft.message);
        if (verdict === "approve_notes") return finish("approved", draft.items, "approved with notes", null, null, draft.message);
        if (r < maxRounds) st.trace.push({ agent: "Controller", round: r, summary: `Returned ${iss.length} issue(s) to Finder and Recommender for round ${r + 1}.` });
      }
      const reason = "The second review still found problems.";
      st.trace.push({ agent: "Controller", round: st.round, summary: reason + " Showing basic matches from verified catalog fields." });
      return finish("fallback", fallbackResults(n, pool), "fallback", reason + " These basic matches come straight from the catalog and were not reviewed by the AI helpers.");
    }

    return { run, eligible, rank, SEEDED_FAULTS };
  }

  window.DeviceMatchSim = { make, SEEDED_FAULTS };
})();
