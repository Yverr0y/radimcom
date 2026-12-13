// ---------- SETTINGS › CALENDAR: meteor showers and ham contests (hamcal.py, hamcal.css) ----------
// Loaded after app.js and uses its globals ($, escHtml, store, recall). app.js calls hcOpened when a CALENDAR sub-page
// opens; the lists are asked for again only when older than HC_STALE_MS. All times in UTC.
// Cost: no timer, nothing while the page is closed; the launcher computes the lists on request (a few ms) and downloads
// the WA7BNM calendar at most once a day.

const HC_STALE_MS = 10 * 60 * 1000;
const HC_WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const HC_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const HC_MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const hc = { met: null, metAt: 0, con: null, conAt: 0, filt: recall("hcFilt") || "all", weekly: recall("hcWeekly") === "1", sel: -1, det: {} };

const hcPad = (n) => String(n).padStart(2, "0");
const hcHm = (d) => `${hcPad(d.getUTCHours())}:${hcPad(d.getUTCMinutes())}`;
const hcDay = (d) => `${HC_WD[d.getUTCDay()]} ${d.getUTCDate()} ${HC_MON[d.getUTCMonth()]}`;
/** "14:00–18:00", "00:00–24:00", "12:00 → Sun 12:00" (UTC). */
function hcSpan(a, b) {
  const sameDay = a.toISOString().slice(0, 10) === b.toISOString().slice(0, 10);
  const toMidnight = b - a <= 86400000 && b.getUTCHours() === 0 && b.getUTCMinutes() === 0 && b.getUTCDate() !== a.getUTCDate();
  if (sameDay) return `${hcHm(a)}–${hcHm(b)}`;
  if (toMidnight) return `${hcHm(a)}–24:00`;
  return `${hcHm(a)} → ${HC_WD[b.getUTCDay()]} ${hcHm(b)}`;
}
/** "in 2 d 5 h", "in 3 h 20 min", "now". */
function hcIn(ms) {
  if (ms <= 0) return "now";
  const m = Math.round(ms / 60000), h = Math.floor(m / 60), d = Math.floor(h / 24);
  return d ? `in ${d} d ${h % 24} h` : h ? `in ${h} h ${m % 60} min` : `in ${m} min`;
}
const hcLine = (k, v, tip) => `<div class="hc-l"${tip ? ` title="${escHtml(tip)}"` : ""}><small>${k}</small><span>${v}</span></div>`;

async function hcGet(path) {
  const r = await fetch(path);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

/** A CALENDAR sub-page was opened (app.js setSubOpened). */
function hcOpened(name) {
  if (name === "cal:met") hcMetLoad();
  if (name === "cal:con") hcConLoad(false);
}

// ---------- METEORS ----------
async function hcMetLoad() {
  if (hc.met && Date.now() - hc.metAt < HC_STALE_MS) { hcMetRender(); return; }
  try {
    hc.met = await hcGet("/api/hamcal/meteors");
    hc.metAt = Date.now();
  } catch (e) {
    $("hcNextSt").textContent = e.message;
    $("hcNextSt").classList.add("err");
    return;
  }
  $("hcNextSt").classList.remove("err");
  hcMetRender();
}

function hcMetRender() {
  const d = hc.met, now = Date.now(), sh = d.showers || [];
  const zhr = (s) => (s.zhr == null ? "var" : String(s.zhr));
  const alt = (s) => (s.alt == null ? "—" : `${s.alt}°`);
  const next = sh.find((s) => Date.parse(s.peak) >= now);
  const act = sh.filter((s) => s.active);
  // NEXT PEAK
  $("hcNextB").classList.toggle("lit", !!next);
  if (next) {
    const p = new Date(next.peak);
    $("hcNextSt").textContent = hcIn(p - now);
    $("hcNext").innerHTML = `<div class="hc-big" title="${escHtml(next.name)} (${next.code})"><b>${next.code}</b> ${escHtml(next.name)}</div>` +
      hcLine("PEAK", `${hcDay(p)} ${hcHm(p)} UTC`, `Solar longitude ${next.lam}° (J2000.0), about ±1 h`) +
      hcLine("RATE", `ZHR ${zhr(next)} · ${next.v} km/s · r ${next.r}`) +
      hcLine("RADIANT", next.day ? "daytime: radio / radar only" : `up to ${alt(next)} at the station`);
  } else {
    $("hcNextSt").textContent = "";
    $("hcNext").innerHTML = '<span class="note">No peak in the next 12 months</span>';
  }
  // ACTIVE NOW
  $("hcActSt").textContent = act.length ? `${act.length} shower${act.length > 1 ? "s" : ""}` : "none";
  $("hcActB").classList.toggle("lit", act.length > 0);
  $("hcAct").innerHTML = act.length ? act.slice(0, 5).map((s) => {
    const p = new Date(s.peak), past = Date.parse(s.peak) < now;
    const tip = `${s.name}: active ${hcDay(new Date(s.start))} – ${hcDay(new Date(s.end))}, peak ${hcDay(p)} ${hcHm(p)} UTC, ZHR ${zhr(s)}`;
    return `<div class="hc-l" title="${escHtml(tip)}"><small>${s.code}</small><span>${escHtml(s.name)}</span>` +
      `<em>${past ? "peak was" : "peak"} ${p.getUTCDate()} ${HC_MON[p.getUTCMonth()]} · ZHR ${zhr(s)}</em></div>`;
  }).join("") + (act.length > 5 ? `<span class="note">+ ${act.length - 5} more in the table</span>` : "")
    : '<span class="note">No shower is active now (only the sporadic meteors)</span>';
  // AT THE STATION
  $("hcMetLat").textContent = `${Math.abs(d.lat).toFixed(1)}° ${d.lat >= 0 ? "N" : "S"}`;
  $("hcMetInfo").innerHTML =
    hcLine("MAX ALT", "90° − |latitude − radiant declination|", "The highest the radiant gets at the station; — = it never rises here") +
    hcLine("RADIO", "daytime showers count too (GRAVES, MS)", "Meteor scatter and the GRAVES 143.050 MHz echoes hear the daytime showers as well as the night ones") +
    hcLine("PEAKS", "IMO λ⊙, computed here, ±1 h", "The peak times come from the solar longitudes of the IMO working list (J2000.0), computed for each year here; no internet needed");
  // the table
  $("hcMetList").innerHTML = sh.map((s) => {
    const p = new Date(s.peak), a = new Date(s.start), b = new Date(s.end);
    const cls = [s.active ? "run" : "", s === next ? "next" : "", s.day ? "day" : ""].filter(Boolean).join(" ");
    const actTxt = `${a.getUTCDate()} ${HC_MON[a.getUTCMonth()]} – ${b.getUTCDate()} ${HC_MON[b.getUTCMonth()]}`;
    return `<tr class="${cls}"><td>${s.code}</td><td title="${escHtml(s.name)}${s.day ? " – daytime shower: radio / radar only" : ""}">${escHtml(s.name)}${s.day ? ' <i class="hc-tag">DAY</i>' : ""}</td>` +
      `<td title="${actTxt}">${actTxt}</td><td title="${hcDay(p)} ${hcHm(p)} UTC">${hcDay(p)} ${hcHm(p)}</td><td>${s.lam.toFixed(1)}°</td>` +
      `<td>${zhr(s)}</td><td>${s.v}</td><td title="RA ${s.ra}°, Dec ${s.dec > 0 ? "+" : ""}${s.dec}°">${s.ra}° ${s.dec > 0 ? "+" : ""}${s.dec}°</td><td>${alt(s)}</td></tr>`;
  }).join("");
}

// ---------- CONTESTS ----------
async function hcConLoad(force) {
  if (!force && hc.con && Date.now() - hc.conAt < HC_STALE_MS) { hcConRender(); return; }
  $("hcSrcSt").textContent = force ? "downloading…" : "…";
  try {
    hc.con = await hcGet(`/api/hamcal/contests${force ? "?refresh=1" : ""}`);
    hc.conAt = Date.now();
  } catch (e) {
    $("hcSrcSt").textContent = e.message;
    $("hcSrcB").classList.add("bad");
    return;
  }
  hcConRender();
}

function hcShown() {
  const f = hc.filt;
  return (hc.con.contests || []).filter((c) => (hc.weekly || !c.weekly)
    && (f === "all" || (f === "okom" && c.cc) || (f === "hf" && c.cls === "hf") || (f === "vhf" && c.cls === "vhf")));
}

function hcConRender() {
  const d = hc.con, all = d.contests || [];
  for (const b of $("hcFilt").querySelectorAll("[data-f]")) b.classList.toggle("on", b.dataset.f === hc.filt);
  $("hcWeekly").classList.toggle("on", hc.weekly);
  // THIS WEEKEND (the series only with SERIES on)
  const ws = new Date(d.weekend[0]), we = new Date(Date.parse(d.weekend[1]) - 1000);   // Sunday, not the Monday 00:00 end
  const wk = all.filter((c) => c.weekend && (hc.weekly || !c.weekly));
  $("hcWkSt").textContent = `${ws.getUTCDate()}–${we.getUTCDate()} ${HC_MON[we.getUTCMonth()]}${wk.length ? ` · ${wk.length}` : ""}`;
  $("hcWkB").classList.toggle("lit", wk.some((c) => c.running));
  const wkTop = [...wk].sort((a, b) => (b.cc ? 1 : 0) - (a.cc ? 1 : 0) || (b.src !== "wa") - (a.src !== "wa") || a.start.localeCompare(b.start)).slice(0, 5)
    .sort((a, b) => a.start.localeCompare(b.start));
  $("hcWk").innerHTML = wk.length ? wkTop.map((c) => {
    const a = new Date(c.start), b = new Date(c.end), i = all.indexOf(c);
    return `<div class="hc-l hc-pick${c.running ? " run" : ""}" data-i="${i}" title="${escHtml(c.name)}: ${hcDay(a)} ${hcSpan(a, b)} UTC${c.bands ? ", " + escHtml(c.bands) : ""}${c.modes ? ", " + escHtml(c.modes) : ""}">` +
      `<small>${HC_WD[a.getUTCDay()].toUpperCase()} ${hcHm(a)}</small><span>${escHtml(c.name)}</span>${c.cc ? `<i class="hc-cc">${c.cc}</i>` : ""}</div>`;
  }).join("") + (wk.length > wkTop.length ? `<span class="note">+ ${wk.length - wkTop.length} more in the table (lit)</span>` : "")
    : '<span class="note">No contest this weekend</span>';
  // SOURCES
  const src = d.sources || [], bad = src.filter((x) => x.err);
  $("hcSrcB").classList.toggle("warn", bad.length > 0);
  $("hcSrcB").classList.remove("bad");
  $("hcSrcSt").textContent = !bad.length ? "OK" : bad.length === src.length ? "built-in only" : `${bad.length} offline`;
  const when = (x) => (x.at ? `${hcDay(new Date(x.at))} ${hcHm(new Date(x.at))} UTC` : "—");
  const szr = src.filter((x) => x.name.startsWith("SZR")), wa = src.find((x) => x.name === "WA7BNM") || {};
  const srcLine = (label, xs, what) => {
    const err = xs.map((x) => x.err).filter(Boolean).join("; ");
    return hcLine(label, err && xs.every((x) => !x.n) ? `<b class="err">${escHtml(err)}</b>`
      : `${xs.map((x) => x.n).join(" + ")} contests · ${when(xs[0] || {})}${err ? ' · <b class="err">old</b>' : ""}`, err || what);
  };
  $("hcSrc").innerHTML =
    hcLine("BUILT-IN", `${d.rules} contests (rules, offline too)`, "Recurring contests computed here: the big world-wide ones and the Czech / Slovak ones") +
    hcLine("OWN", `${d.own} in data\\hamcal.json${d.own_bad ? ` · <b class="err">${d.own_bad} bad</b>` : ""}`, `Own contests: ${d.own_path} (the same form as the built-in rules, see hamcal.py)`) +
    srcLine("SZR", szr, "Slovak Amateur Radio Association, hamradio.sk: the KV + VKV contest calendars (iCal), Czech and Slovak contests first; downloaded at most once a day while this page is used") +
    srcLine("WA7BNM", [wa], "WA7BNM Contest Calendar, www.contestcalendar.com (Bruce Horn, WA7BNM): downloaded at most once a day while this page is used");
  // the table, by month
  const rows = [];
  let mon = "";
  for (const c of hcShown()) {
    const a = new Date(c.start), b = new Date(c.end), i = all.indexOf(c);
    const m = `${HC_MONTH[a.getUTCMonth()]} ${a.getUTCFullYear()}`;
    if (m !== mon) { mon = m; rows.push(`<tr class="hc-mon"><td>${m.toUpperCase()}</td>${"<td></td>".repeat(5)}</tr>`); }
    const cls = [c.running ? "run" : "", c.weekend ? "wk" : "", i === hc.sel ? "sel" : ""].filter(Boolean).join(" ");
    const span = hcSpan(a, b) + (c.local ? " local" : "");
    rows.push(`<tr class="${cls}" data-i="${i}"><td title="${hcDay(a)} ${a.getUTCFullYear()}">${hcDay(a)}</td><td title="${escHtml(c.time || span)}">${span}</td>` +
      `<td title="${escHtml(c.name)}">${escHtml(c.name)}</td><td title="${escHtml(c.bands)}">${escHtml(c.bands) || "—"}</td>` +
      `<td title="${escHtml(c.modes)}">${escHtml(c.modes) || "—"}</td><td${c.cc ? ` title="${c.cc}: Czech / Slovak contest"` : ""}>${c.cc ? `<i class="hc-cc">${c.cc}</i>` : ""}</td></tr>`);
  }
  $("hcConList").innerHTML = rows.join("") || '<tr class="hc-empty"><td>No contest with this filter</td><td></td><td></td><td></td><td></td><td></td></tr>';
  hcDetRender();
}

const HC_SRC = { rule: "built-in rule", own: "data\\hamcal.json", szr: "SZR (hamradio.sk)", wa: "WA7BNM" };
const hcSrcTxt = (src) => src.split("+").map((x) => HC_SRC[x] || x).join(" + ");
function hcDetRender() {
  const c = hc.con && hc.con.contests[hc.sel];
  $("hcDetB").classList.toggle("lit", !!c);
  if (!c) { $("hcDetSt").textContent = "click a row"; $("hcDet").innerHTML = '<span class="note">The details of the contest clicked in the table</span>'; return; }
  const a = new Date(c.start), b = new Date(c.end), x = c.ref ? hc.det[c.ref] : null;
  $("hcDetSt").textContent = c.running ? "running now" : hcIn(a - Date.now());
  const bands = c.bands || (x && x.bands) || "—", modes = c.modes || (x && x.mode) || "—";
  $("hcDet").innerHTML = `<div class="hc-big" title="${escHtml(c.name)}">${escHtml(c.name)}</div>` +
    hcLine("WHEN", `${hcDay(a)} ${hcSpan(a, b)} UTC`, c.time || "") +
    hcLine("BANDS", `${escHtml(bands)} · ${escHtml(modes)}`, `Bands: ${bands}; modes: ${modes}`) +
    (x && x.exchange ? hcLine("EXCH", escHtml(x.exchange), x.exchange) : "") +
    hcLine("FROM", escHtml(hcSrcTxt(c.src)) + (c.url ? ` · <a href="${escHtml(c.url)}" target="_blank" rel="noopener">SZR</a>` : "") + (x && x.rules ? ` · <a href="${escHtml(x.rules)}" target="_blank" rel="noopener">rules</a>` : "")
      + (c.ref ? ` · <a href="${escHtml((x && x.url) || `https://www.contestcalendar.com/contestdetails.php?ref=${c.ref}`)}" target="_blank" rel="noopener">WA7BNM</a>` : ""),
      (x && x.error) || `${hcSrcTxt(c.src)}${x && x.rules ? ` · rules: ${x.rules}` : ""}`) +
    `<div class="rig-ctl hc-log"><div class="keys rc-keys"><button class="key" id="hcToLog" title="Open this contest in HAMLOG › CONTEST: a new contest log with this template (or the one already made for it)">▶ CONTEST LOG</button></div>` +
    `<span class="note" title="HAMLOG › CONTEST template${c.tpl_auto ? " (guessed: VHF+ = EDI per band, HF = general RST + serial; or make the log in HAMLOG › CONTEST › NEW CONTEST with another template)" : ""}: ${escHtml(hcTplName(c))}">${escHtml(hcTplName(c))}${c.tpl_auto ? " (guessed)" : ""}</span></div>`;
  if (c.ref && !x) {
    hc.det[c.ref] = { loading: true };
    hcGet(`/api/hamcal/detail?ref=${encodeURIComponent(c.ref)}`).then((r) => { hc.det[c.ref] = r; })
      .catch((e) => { hc.det[c.ref] = { error: e.message }; }).finally(() => { if (hc.con.contests[hc.sel] === c) hcDetRender(); });
  }
}

const hcTplName = (c) => (hc.con.templates || {})[c.tpl] || c.tpl;
/** ▶ CONTEST LOG: the log of this contest in HAMLOG › CONTEST ("<name> <year>"): made with its template the first
 *  time, made active the next times; then the HAMLOG tab opens with CONTEST shown (contest.js, hamlog.js). */
async function hcToLog(c) {
  const name = `${c.name} ${new Date(c.start).getUTCFullYear()}`;
  $("hcDetSt").textContent = "…";
  try {
    const info = await hlApi("/api/contest");
    const old = (info.runs || []).find((r) => r.name === name);
    if (old) await hlApi("/api/contest", { cmd: "active", id: old.id });
    else await hlApi("/api/contest", { cmd: "run", tpl: c.tpl, name });
  } catch (e) {
    $("hcDetSt").textContent = e.message;
    return;
  }
  $("hcDetSt").textContent = "";
  setHlOn(true);
  if ($("ctBox").hidden) ctSetOn(true);
  else ctLoad();
}
$("hcDet").addEventListener("click", (e) => {
  const c = hc.con && hc.con.contests[hc.sel];
  if (c && e.target.closest("#hcToLog")) hcToLog(c);
});

$("hcConList").addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-i]");
  if (!tr) return;
  hc.sel = Number(tr.dataset.i);
  for (const r of $("hcConList").querySelectorAll("tr.sel")) r.classList.remove("sel");
  tr.classList.add("sel");
  hcDetRender();
});
$("hcWk").addEventListener("click", (e) => {
  const p = e.target.closest(".hc-pick");
  if (!p) return;
  hc.sel = Number(p.dataset.i);
  hcConRender();
  $("hcConList").querySelector("tr.sel")?.scrollIntoView({ block: "nearest" });
});
$("hcFilt").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !hc.con) return;
  if (b.id === "hcWeekly") { hc.weekly = !hc.weekly; store("hcWeekly", hc.weekly ? "1" : "0"); }
  else { hc.filt = b.dataset.f; store("hcFilt", hc.filt); }
  hcConRender();
});
$("hcRefresh").addEventListener("click", () => hcConLoad(true));

// ---------- GRAVES: the active meteor showers in the head of DECODERS › UTILITY › GRAVES ----------
// The same list as CALENDAR › METEORS (hc.met, asked again after HC_STALE_MS). Filled only while the head of the GRAVES
// card is on the screen (an IntersectionObserver: the page, the tab, a hidden card) and redrawn once a minute then
// (the countdown); nothing otherwise.
let hcMtTimer = null;
function hcMtShower() {
  const el = $("mtShower"), d = hc.met;
  const act = d ? (d.showers || []).filter((s) => s.active).sort((a, b) => (b.zhr ?? 0) - (a.zhr ?? 0)) : [];
  el.hidden = !act.length;
  if (!act.length) return;
  const now = Date.now(), zhr = (s) => (s.zhr == null ? "var" : s.zhr);
  const peak = (s) => {
    const p = new Date(s.peak), ms = p - now;
    return Math.abs(ms) < 86400000 ? `peak ${ms >= 0 ? hcIn(ms) : "now"}` : `peak ${ms > 0 ? "" : "was "}${p.getUTCDate()} ${HC_MON[p.getUTCMonth()]}`;
  };
  const [m, ...rest] = act;
  el.classList.toggle("near", Math.abs(Date.parse(m.peak) - now) < 86400000);   // within a day of the peak: lit
  el.innerHTML = `<b>${m.code}</b> ${escHtml(m.name)}${m.day ? ' <i class="hc-tag">DAY</i>' : ""} · ${peak(m)} · ZHR ${zhr(m)}` +
    rest.map((s) => ` <span class="mt-sh-more">· ${s.code} ${escHtml(s.name)} ${zhr(s)}</span>`).join("");
  el.title = "Meteor showers active now (IMO, SETTINGS › CALENDAR › METEORS):\n" + act.map((s) => {
    const p = new Date(s.peak);
    return `${s.code} ${s.name}${s.day ? " (daytime: radio only)" : ""}: active ${hcDay(new Date(s.start))} – ${hcDay(new Date(s.end))}, ` +
      `peak ${hcDay(p)} ${hcHm(p)} UTC, ZHR ${zhr(s)}, ${s.v} km/s`;
  }).join("\n");
}
async function hcMtTick() {
  if (!hc.met || Date.now() - hc.metAt > HC_STALE_MS) {
    try { hc.met = await hcGet("/api/hamcal/meteors"); hc.metAt = Date.now(); } catch (e) { return; }
  }
  hcMtShower();
}
new IntersectionObserver((ents) => {
  const shown = ents[ents.length - 1].isIntersecting;
  if (shown && !hcMtTimer) { hcMtTick(); hcMtTimer = setInterval(hcMtTick, 60000); }
  if (!shown && hcMtTimer) { clearInterval(hcMtTimer); hcMtTimer = null; }
}).observe($("mtShower").parentElement);
