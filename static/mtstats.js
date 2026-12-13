// DECODERS › GRAVES › STATS: LAST HOUR (per minute) and LAST DAY (per 15 minutes), meteor echoes from the HISTORY archive
// (meteor_hist.py, /api/meteors/histcounts), drawn as the 48-hour chart (underdense green, overdense amber on top).
// Fetched every MTS_REFRESH_MS only while STATS is shown; a resize draws the kept data again.

const MTS_REFRESH_MS = 10000;
const MTS_CHARTS = [
  { id: "mtsHour", n: "mtsHourN", span: 3600, bin: 60, tick: 600, unit: "minute" },
  { id: "mtsDay", n: "mtsDayN", span: 86400, bin: 900, tick: 3 * 3600, unit: "15 minutes" },
];
var mtsData = { at: 0, base: "", busy: false };
const mtsUtc = (t) => new Date(t * 1000).toISOString().slice(11, 16);
const mtsShown = () => mtShown() && recall("mtTab") === "stats" && !document.hidden;

function mtsDraw(c, r) {
  const el = document.getElementById(c.id);
  if (!el || !r || !el.clientWidth) return;
  const H = 120, W = mtSvg(c.id, H), B = 16, n = r.under.length, bw = W / n;
  const max = Math.max(5, ...r.under.map((u, i) => u + r.over[i]));
  const y = (v) => H - B - (v / max) * (H - B - 12);
  let s = `<text x="3" y="10">${max}</text>`;
  if (r.since > r.t0) {           // before the archive started: no data, not zero
    const xs = Math.min(W, ((r.since - r.t0) / r.bin) * bw);
    s += `<rect class="mts-nodata" x="0" y="12" width="${xs.toFixed(1)}" height="${H - B - 12}"><title>No data before ${mtsUtc(r.since)} UTC (the HISTORY archive starts there)</title></rect>`;
    if (xs > 70) s += `<text class="mts-ndt" x="${(xs / 2).toFixed(1)}" y="${(H - B) / 2 + 6}" text-anchor="middle">no data</text>`;
  }
  let tot = 0;
  for (let i = 0; i < n; i++) {
    const u = r.under[i], o = r.over[i], t = r.t0 + i * r.bin, x0 = i * bw;
    tot += u + o;
    const tip = `<title>${mtsUtc(t)}–${mtsUtc(t + r.bin)} UTC · ${u} underdense + ${o} overdense</title>`;
    if (u) s += `<rect class="mt-under" x="${(x0 + 0.5).toFixed(1)}" y="${y(u).toFixed(1)}" width="${Math.max(1, bw - 1.5).toFixed(1)}" height="${(H - B - y(u)).toFixed(1)}">${tip}</rect>`;
    if (o) s += `<rect class="mt-over" x="${(x0 + 0.5).toFixed(1)}" y="${y(u + o).toFixed(1)}" width="${Math.max(1, bw - 1.5).toFixed(1)}" height="${(y(u) - y(u + o)).toFixed(1)}">${tip}</rect>`;
    if (Math.round(t) % c.tick === 0) {
      s += `<line class="mt-gl" x1="${x0.toFixed(1)}" x2="${x0.toFixed(1)}" y1="12" y2="${H - B}"/><text x="${(x0 + 2).toFixed(1)}" y="${H - 3}">${mtsUtc(t)}</text>`;
    }
  }
  s += `<line class="mt-gl" x1="0" x2="${W}" y1="${H - B}" y2="${H - B}"/>`;
  el.innerHTML = s;
  el._w = el.clientWidth;
  const rate = c.span === 3600 ? `${tot} in 60 min` : `${tot} in 24 h · ${(tot / 24).toFixed(1)} /h`;
  const nEl = document.getElementById(c.n);
  if (nEl && nEl.textContent !== `· ${rate}`) nEl.textContent = `· ${rate}`;
}

async function mtsLoad() {
  const v = mtVfo();
  if (!v || mtsData.busy) return;
  mtsData.busy = true;
  try {
    const rs = await Promise.all(MTS_CHARTS.map((c) => fetch(v.base + `/api/meteors/histcounts?span=${c.span}&bin=${c.bin}`).then((r) => r.json())));
    if (v !== mtVfo()) return;
    MTS_CHARTS.forEach((c, i) => { mtsData[c.id] = rs[i].under ? rs[i] : null; mtsDraw(c, mtsData[c.id]); });
    mtsData.at = Date.now();
    mtsData.base = v.base;
  } catch { /* server unreachable: the charts stay */ } finally { mtsData.busy = false; }
}

setInterval(() => {
  if (!mtsShown()) return;
  const v = mtVfo();
  if (Date.now() - mtsData.at >= MTS_REFRESH_MS || (v && v.base !== mtsData.base)) { mtsLoad(); return; }
  for (const c of MTS_CHARTS) {                   // resized: drawn again from the kept data
    const el = document.getElementById(c.id);
    if (el && el.clientWidth && el._w !== el.clientWidth) mtsDraw(c, mtsData[c.id]);
  }
}, 1000);
$("mtTabs").addEventListener("click", () => { if (mtsShown()) mtsLoad(); });
