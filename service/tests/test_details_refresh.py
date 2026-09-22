import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from modelusage_service.server import PAGE


CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_REPO_EVIDENCE = Path(__file__).resolve().parents[2] / "evidence"
_TEMP_EVIDENCE = tempfile.TemporaryDirectory(prefix="modelusage-evidence-")
EVIDENCE = _REPO_EVIDENCE if os.environ.get("MODELUSAGE_WRITE_EVIDENCE") == "1" else Path(_TEMP_EVIDENCE.name)
LIVE = "http://127.0.0.1:17321"


def _card(pid, title, generated_metric, **extra):
    row = {
        "id": pid,
        "title": title,
        "status": "ok",
        "stale": False,
        "scope": extra.pop("scope", "test"),
        "source": "test",
        "sourceTimestamp": "2026-09-10T10:00:00Z",
        "error": None,
        "windows": extra.pop("windows", []),
        "metrics": extra.pop("metrics", {"lifetimeTokens": generated_metric}),
        "models": extra.pop("models", []),
        "notes": extra.pop("notes", ["protocol note"]),
    }
    row.update(extra)
    return row


def _codex_windows(remaining_pct, credits):
    return [
        {
            "id": "codex-primary",
            "label": "Weekly plan",
            "kind": "plan_allowance",
            "unit": "percent",
            "used": None,
            "total": None,
            "remaining": None,
            "usedPercent": 100 - remaining_pct,
            "remainingPercent": remaining_pct,
            "resetsAt": "2026-09-15T03:52:26Z",
            "percentOnly": True,
            "remainingOnly": False,
        },
        {
            "id": "codex-credit-balance",
            "label": "Credit balance",
            "kind": "credit_balance",
            "unit": "credits",
            "used": None,
            "total": None,
            "remaining": credits,
            "usedPercent": None,
            "remainingPercent": None,
            "resetsAt": None,
            "percentOnly": False,
            "remainingOnly": True,
        },
    ]


INTERACT_SCRIPT = """
<script>
function wait(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn) {
  for (let i = 0; i < 80; i++) {
    try { if (fn()) return; } catch (e) {}
    await wait(100);
  }
  throw new Error("timeout wait");
}
function post(payload) {
  return fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}
function lifetime(doc) {
  const rows = [...doc.querySelectorAll("#dialog-body tr")];
  for (const row of rows) {
    const th = row.querySelector("th");
    if (th && th.textContent === "Lifetime tokens") return (row.querySelector("td") || {}).textContent || "";
  }
  return "";
}
function codexCard() { return document.querySelector('article[data-provider-id="codex"]'); }
async function run() {
  await waitFor(() => codexCard());
  const dialog = document.getElementById("provider-dialog");
  codexCard().focus();
  codexCard().click();
  await waitFor(() => dialog && dialog.open);
  const closeBtn = document.getElementById("dialog-close");
  const advanced = document.getElementById("dialog-advanced");
  if (advanced) advanced.open = true;
  document.getElementById("dialog-body").scrollTop = 40;
  const stamp1 = document.getElementById("stamp").textContent;
  const metric1 = lifetime(document);
  const hero1 = (document.querySelector("#dialog-hero .hero-value") || {}).textContent || "";
  await load();
  await waitFor(() => document.getElementById("stamp").textContent !== stamp1);
  const firstId = document.querySelector("article[data-provider-id]").getAttribute("data-provider-id");
  const metric2 = lifetime(document);
  const hero2 = (document.querySelector("#dialog-hero .hero-value") || {}).textContent || "";
  const stamp2 = document.getElementById("stamp").textContent;
  const openAfterRefresh = dialog.open === true;
  const advancedAfter = document.getElementById("dialog-advanced");
  const advancedStillOpen = !!(advancedAfter && advancedAfter.open);
  const focusInside = dialog.contains(document.activeElement);
  document.getElementById("dialog-close").click();
  await waitFor(() => dialog.open === false);
  let focusBack = false;
  try {
    await waitFor(() => document.activeElement && document.activeElement.closest && document.activeElement.closest('[data-provider-id="codex"]'));
    focusBack = true;
  } catch (e) {}
  const focusTag = (document.activeElement && document.activeElement.tagName) || "";
  const focusId = (document.activeElement && document.activeElement.id) || "";
  await load();
  await waitFor(() => document.getElementById("stamp").textContent !== stamp2);
  const stamp3 = document.getElementById("stamp").textContent;
  const closedAfterRefresh = dialog.open === false;
  const space = new KeyboardEvent("keydown", { key: " ", bubbles: true, cancelable: true });
  codexCard().dispatchEvent(space);
  await waitFor(() => dialog.open === true);
  const spaceOpened = dialog.open === true;
  document.getElementById("dialog-close").click();
  await waitFor(() => dialog.open === false);
  const enter = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
  codexCard().dispatchEvent(enter);
  await waitFor(() => dialog.open === true);
  const r = dialog.getBoundingClientRect();
  dialog.dispatchEvent(new MouseEvent("click", { clientX: Math.max(0, r.left - 8), clientY: Math.max(0, r.top - 8), bubbles: true }));
  await waitFor(() => dialog.open === false);
  const payload = {
    openAfterRefresh,
    closedAfterRefresh,
    advancedStillOpen,
    focusInsideAfterRefresh: focusInside,
    focusBack, focusTag, focusId,
    backdropClosed: dialog.open === false,
    spaceOpened,
    reorderedFirst: firstId,
    stamp1, stamp2, stamp3,
    metric1, metric2, hero1, hero2,
    metricsChanged: metric1 !== metric2,
    heroChanged: hero1 !== hero2,
    stampChanged: stamp1 !== stamp2 && stamp2 !== stamp3,
    closeBtnLabel: closeBtn && closeBtn.getAttribute("aria-label"),
  };
  await post(payload);
  document.title = "PASS";
}
run().catch(async (e) => { await post({ error: String(e) }); });
</script>
"""


STATES_HARNESS = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>states-harness</title></head>
<body>
<iframe id="f" src="/" style="width:900px;height:1400px;border:0"></iframe>
<script>
function wait(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn) {
  for (let i = 0; i < 80; i++) {
    try { if (fn()) return; } catch (e) {}
    await wait(100);
  }
  throw new Error("timeout wait");
}
async function run() {
  const f = document.getElementById("f");
  await waitFor(() => f.contentDocument && f.contentDocument.querySelectorAll("article.card").length >= 4);
  const d = f.contentDocument;
  const loadCard = d.querySelector('[data-provider-id="openrouter"]');
  const errCard = d.querySelector('[data-provider-id="zai"]');
  const unkCard = d.querySelector('[data-provider-id="grok"]');
  const hostileCard = d.querySelector('[data-provider-id="codex"]');
  hostileCard.click();
  const dialog = d.getElementById("provider-dialog");
  await waitFor(() => dialog.open);
  const html = d.documentElement.innerHTML;
  const dialogText = d.getElementById("dialog-body").innerText;
  const imgs = d.querySelectorAll("#provider-dialog img, #cards img");
  const payload = {
    loadingHero: (loadCard.querySelector(".usage-number") || {}).textContent || "",
    loadingStatus: (loadCard.querySelector(".status-chip") || {}).textContent || "",
    errorHero: (errCard.querySelector(".usage-number") || {}).textContent || "",
    errorStatus: (errCard.querySelector(".status-chip") || {}).textContent || "",
    unknownHero: (unkCard.querySelector(".usage-number") || {}).textContent || "",
    hostileScope: (hostileCard.querySelector(".scope") || {}).textContent || "",
    dialogHasEscapedLabel: dialogText.includes("<svg onload=alert(1)>weekly"),
    dialogHasModel: dialogText.includes("<img src=x onerror=alert(1)>evil"),
    imgCount: imgs.length,
    hasRawScriptTag: html.includes("<svg onload=alert(1)>weekly") && !html.includes("&lt;svg onload=alert(1)&gt;weekly"),
    loadingIsZero: ((loadCard.querySelector(".usage-number") || {}).textContent || "").trim() === "0",
    errorIsZero: ((errCard.querySelector(".usage-number") || {}).textContent || "").trim() === "0",
    unknownIsZero: ((unkCard.querySelector(".usage-number") || {}).textContent || "").trim() === "0%",
  };
  await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  document.title = "PASS";
}
run().catch(async (e) => {
  await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ error: String(e) }) });
});
</script>
</body></html>
"""


POLISH_HARNESS = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>polish-harness</title>
<style>html,body{margin:0} iframe{border:0;display:block}</style>
</head>
<body>
<iframe id="f" src="/" width="577" height="1300"></iframe>
<script>
function wait(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn) {
  for (let i = 0; i < 100; i++) {
    try { if (fn()) return; } catch (e) {}
    await wait(100);
  }
  throw new Error("timeout wait");
}
function lineCount(el) {
  if (!el) return 0;
  const range = el.ownerDocument.createRange();
  range.selectNodeContents(el);
  return range.getClientRects().length;
}
async function run() {
  const f = document.getElementById("f");
  await waitFor(() => f.contentWindow && f.contentDocument && f.contentDocument.querySelector('[data-provider-id="codex"]'));
  const w = f.contentWindow;
  const d = f.contentDocument;
  const card = (id) => d.querySelector('[data-provider-id="' + id + '"]');
  const text = (el, sel) => ((el && el.querySelector(sel)) || {}).textContent || "";
  const openrouter = card("openrouter");
  const gemini = card("gemini");
  const glm = card("zai");
  const grok = card("grok");
  const codex = card("codex");
  const payload = {
    openrouterHero: text(openrouter, ".usage-number").trim(),
    openrouterLabel: text(openrouter, ".usage-primary .eyebrow").trim(),
    openrouterTitle: text(openrouter, "h2").trim(),
    openrouterBalanceOnly: !!openrouter && !openrouter.querySelector(".session-detail, .reset-panel"),
    geminiLabel: text(gemini, '.session-detail > div > span').trim(),
    geminiSub: text(gemini, ".scope"),
    geminiTitle: text(gemini, "h2").trim(),
    gemini5hUsed: text(gemini, '.session-detail strong').trim(),
    gemini5hReset: text(gemini, '.session-detail p').trim(),
    geminiWeekUsed: text(gemini, '.usage-number').trim(),
    geminiWeekReset: text(gemini, '.reset-panel').trim(),
    glmLabel: text(glm, '.session-detail > div > span').trim(),
    glmExtra: glm ? text(glm, '.usage-primary .eyebrow').trim() : "",
    glm5hUsed: text(glm, '.session-detail strong').trim(),
    glm5hReset: text(glm, '.session-detail p').trim(),
    glmWeekUsed: text(glm, '.usage-number').trim(),
    glmWeekReset: text(glm, '.reset-panel').trim(),
    glmTitle: text(glm, "h2").trim(),
    grokLabel: text(grok, ".usage-primary .eyebrow").trim(),
    grokTitle: text(grok, "h2").trim(),
    codexLabel: text(codex, ".usage-primary .eyebrow").trim(),
    cardHasBar: !!d.querySelector("#cards .bar"),
    overviewHasAbsoluteProse: (d.getElementById("cards").innerText || "").includes("Absolute allowance unavailable"),
  };
  codex.click();
  const dialog = d.getElementById("provider-dialog");
  await waitFor(() => dialog.open);
  const bodyText = d.getElementById("dialog-body").innerText || "";
  payload.dialogHasAbsoluteProse = bodyText.includes("Absolute allowance unavailable");
  const ampTd = [...d.querySelectorAll("#dialog-body table.wide td")].find(td => (td.textContent || "").includes("Weekly"));
  payload.ampWindowText = ampTd ? ampTd.textContent : "";
  payload.ampInjected = !!(ampTd && ampTd.querySelector("b, img, script"));
  payload.ampVisibleEntities = !!(ampTd && (ampTd.textContent.includes("&amp;") || ampTd.textContent.includes("&lt;")));
  const modelTd = [...d.querySelectorAll("#dialog-body td")].find(td => (td.textContent || "").includes("cost &"));
  payload.ampModelText = modelTd ? modelTd.textContent : "";
  const headings = [...d.querySelectorAll("#dialog-body h3, #dialog-body th")].map(el => el.textContent.trim()).join(" | ");
  payload.metricHeadings = headings;
  const wide = [...d.querySelectorAll("#dialog-body table.wide")].find(table => [...table.querySelectorAll("th")].some(th => th.textContent.trim() === "Remaining"));
  payload.tableMinPx = wide ? parseFloat(w.getComputedStyle(wide).minWidth) : 0;
  const ths = wide ? [...wide.querySelectorAll("th")] : [];
  const thNamed = (name) => ths.find(th => (th.textContent || "").trim() === name);
  payload.windowLines = lineCount(thNamed("Window"));
  payload.usedLines = lineCount(thNamed("Used"));
  payload.remainingLines = lineCount(thNamed("Remaining"));
  payload.totalLines = lineCount(thNamed("Total"));
  payload.pageWithinViewport = d.documentElement.scrollWidth <= d.documentElement.clientWidth + 2;
  d.getElementById("dialog-close").click();
  await waitFor(() => dialog.open === false);

  codex.click();
  await waitFor(() => dialog.open);
  const pendingClose = w.load();
  d.getElementById("dialog-close").click();
  await waitFor(() => dialog.open === false);
  await fetch("/gate", { method: "POST" });
  await pendingClose;
  payload.closedStayedClosed = dialog.open === false;

  openrouter.click();
  await waitFor(() => dialog.open);
  const pendingSwitch = w.load();
  card("zai").click();
  await waitFor(() => (d.getElementById("dialog-title").textContent || "").includes("GLM"));
  await fetch("/gate", { method: "POST" });
  await pendingSwitch;
  payload.activeAfterSwitch = (d.getElementById("dialog-title").textContent || "").trim();
  payload.switchStayedOpen = dialog.open === true;
  d.getElementById("dialog-close").click();
  await waitFor(() => dialog.open === false);

  card("codex").focus();
  payload.focusBeforeRefresh = (d.activeElement && d.activeElement.id) || "";
  const pendingFocus = w.load();
  await fetch("/gate", { method: "POST" });
  await pendingFocus;
  await wait(50);
  payload.focusAfterRefresh = (d.activeElement && d.activeElement.id) || "";

  card("zai").click();
  await waitFor(() => dialog.open);
  const pendingGone = w.load();
  await fetch("/gate", { method: "POST" });
  await pendingGone;
  await wait(50);
  payload.dialogClosedAfterGone = dialog.open === false;
  payload.focusAfterGone = (d.activeElement && d.activeElement.id) || "";
  const or2 = card("openrouter");
  payload.unknownOpenrouterHero = text(or2, ".usage-number").trim();

  await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  document.title = "PASS";
}
run().catch(async (e) => {
  await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ error: String(e) }) });
});
</script>
</body></html>
"""


THEME_HARNESS = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>theme-shot</title>
<style>html,body{margin:0;background:#888} iframe{border:0;display:block}</style>
</head>
<body>
<iframe id="f" src="/" width="WIDTH" height="HEIGHT"></iframe>
<script>
function wait(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn) {
  for (let i = 0; i < 80; i++) {
    try { if (fn()) return; } catch (e) {}
    await wait(100);
  }
  throw new Error("timeout wait");
}
waitFor(() => document.getElementById("f").contentDocument && document.getElementById("f").contentDocument.querySelector("article.card")).then(async () => {
  const doc = document.getElementById("f").contentDocument;
  doc.documentElement.setAttribute("data-theme", "THEME");
  const btn = doc.querySelector('[data-theme-set="THEME"]');
  if (btn) btn.click();
  if ("OPEN" === "1") {
    const card = doc.querySelector("article.card");
    if (card) card.click();
    await wait(400);
  }
  document.title = "READY";
});
</script>
</body></html>
"""


PAIRED_HARNESS = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>paired-harness</title></head>
<body>
<iframe id="f" src="/" width="1100" height="1400"></iframe>
<script>
function wait(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn) {
  for (let i = 0; i < 80; i++) {
    try { if (fn()) return; } catch (e) {}
    await wait(100);
  }
  throw new Error("timeout wait");
}
async function run() {
  const f = document.getElementById("f");
  await waitFor(() => f.contentDocument && f.contentDocument.querySelector('[data-provider-id="gemini"]'));
  const d = f.contentDocument;
  const card = (id) => d.querySelector('[data-provider-id="' + id + '"]');
  const text = (el, sel) => ((el && el.querySelector(sel)) || {}).textContent || "";
  const gemini = card("gemini");
  const glm = card("zai");
  const openrouter = card("openrouter");
  gemini.click();
  const dialog = d.getElementById("provider-dialog");
  await waitFor(() => dialog.open);
  const bodyText = d.getElementById("dialog-body").innerText || "";
  const adv = d.getElementById("dialog-advanced");
  if (adv) adv.open = true;
  const advText = (d.getElementById("dialog-advanced") || {}).innerText || "";
  const payload = {
    deepseekTitle: text(openrouter, "h2").trim(),
    gemini5hUsed: text(gemini, '.session-detail strong').trim(),
    gemini5hReset: text(gemini, '.session-detail p').trim(),
    geminiWeekUsed: text(gemini, '.usage-number').trim(),
    geminiWeekReset: text(gemini, '.reset-panel').trim(),
    geminiNote: text(gemini, ".scope").trim(),
    geminiTz: text(gemini, ".reset-bottom").trim(),
    glm5hUsed: text(glm, '.session-detail strong').trim(),
    glm5hReset: text(glm, '.session-detail p').trim(),
    glmWeekUsed: text(glm, '.usage-number').trim(),
    glmWeekReset: text(glm, '.reset-panel').trim(),
    dialogHasFlashHigh: bodyText.includes("gemini-3.8-flash-high"),
    dialogHasIst: bodyText.includes("IST"),
    dialogHasUtc: advText.includes("2026-09-10T11:51:31Z") || bodyText.includes("2026-09-10T11:51:31Z"),
    dialogHasShared: bodyText.toLowerCase().includes("shared gemini"),
  };
  await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  document.title = "PASS";
}
run().catch(async (e) => {
  await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ error: String(e) }) });
});
</script>
</body></html>
"""


def _serve(page, routes):
    state = {"result": None, "n": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                body, ctype = page.encode("utf-8"), "text/html; charset=utf-8"
            elif path in routes:
                item = routes[path]
                if callable(item):
                    body, ctype = item(state)
                else:
                    body, ctype = item
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            path = urlparse(self.path).path
            if path == "/result":
                state["result"] = json.loads(raw.decode("utf-8") or "{}")
            elif path == "/gate":
                state["gate"] = True
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, state


def _run_chrome(url, profile, window="1100,1400", extra=None, virtual_time=True):
    profile = Path(profile)
    shutil.rmtree(profile, ignore_errors=True)
    profile.mkdir(parents=True)
    chrome = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--disable-extensions",
        f"--user-data-dir={profile}",
        f"--window-size={window}",
        url,
    ]
    if virtual_time:
        chrome.insert(-1, "--virtual-time-budget=12000")
    if extra:
        chrome[1:1] = extra
    try:
        try:
            subprocess.run(chrome, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            pass
    finally:
        shutil.rmtree(profile, ignore_errors=True)


class DetailsRefreshTests(unittest.TestCase):
    def test_reset_credit_cards_and_details(self):
        # Exercise the actual pure page rendering functions without a browser.
        script = PAGE.read_text().split("<script>", 1)[1].split('    const dialog = document', 1)[0]
        checks = r"""
const assert = require('node:assert/strict');
const p = {id: 'codex', status: 'ok', metrics: {
  rateLimitResetCreditsAvailable: 3,
  rateLimitResetCredits: [
    {title: '<img onerror=bad>', status: 'available', expiresAt: '2099-10-05T04:20:38Z'},
    {title: 'Full reset', status: 'available', expiresAt: '2099-09-21T08:12:21Z'},
    {title: 'Used reset', status: 'consumed', expiresAt: '2099-09-01T00:00:00Z'},
    {title: 'Old reset', status: 'available', expiresAt: '2020-01-01T00:00:00Z'}
  ]
}};
let html = renderCard(p);
assert.match(html, /Resets available/);
assert.match(html, />3</);
assert.match(html, /21 Sept|21 Sep/);
assert.match(html, /IST/);
assert.doesNotMatch(html, /\b1 Sept|\b1 Sep/);
let detail = dialogHtml(p);
assert.match(detail, /How to use/);
assert.match(detail, /90%/);
assert.match(detail, /&lt;img onerror=bad&gt;/);
assert.doesNotMatch(detail, /<img onerror=bad>/);
p.metrics = {rateLimitResetCreditsAvailable: 0, rateLimitResetCredits: []};
assert.match(renderCard(p), />0</);
assert.match(renderCard(p), /No available credits/);
for (const bad of [null, true, -1, 1.5, '3']) {
  p.metrics = {rateLimitResetCreditsAvailable: bad};
  assert.match(renderCard(p), /unavailable/);
}
p.metrics = {rateLimitResetCreditsAvailable: 1, rateLimitResetCredits: [{status:'available', expiresAt:null}]};
assert.match(renderCard(p), /Expiry not reported/);
const grok = {id:'grok', status:'ok', metrics:{}};
assert.match(renderCard(grok), /Resets available/);
assert.match(dialogHtml(grok), /does not report reset-credit/);
assert.doesNotMatch(renderCard({id:'zai',metrics:{}}), /Resets available/);
p.stale = true;
assert.match(renderCard(p), /Last reported/);
"""
        result = subprocess.run([shutil.which("node") or "node", "-e", script + checks], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_weekly_overview_order_balance_and_unknowns(self):
        script = PAGE.read_text().split("<script>", 1)[1].split('    const dialog = document', 1)[0]
        checks = r"""
const assert = require('node:assert/strict');
assert.deepEqual(orderedProviders(['omniroute','zai','gemini','grok','openrouter','claude','codex'].map(id=>({id}))).map(p=>p.id), ['codex','claude','grok','gemini','openrouter','zai']);
for (const [id, weekly, session] of [['codex','codex-primary',null],['claude','claude-weekly','claude-five-hour'],['grok','grok-included-allowance',null],['gemini','agy-gemini-weekly','agy-gemini-5h'],['zai','weekly','rolling_5h']]) {
  const windows = [{id:weekly,usedPercent:73,resetsAt:'2099-09-21T08:12:00Z'}];
  if(session) windows.push({id:session,usedPercent:11});
  const html=renderCard({id,status:'ok',windows});
  assert.match(html, /usage-number[^>]*>73/);
  assert.match(html, /Next weekly reset/);
  assert.match(html, /1:42 pm IST/);
  assert.ok(html.indexOf('Next weekly reset') < html.indexOf('card-tail'));
  if(session) assert.match(html, /11% used/);
  const missing=renderCard({id,status:'error',windows:[]});
  assert.match(missing,/Unavailable/);
  assert.match(missing,/Not reported/);
  assert.doesNotMatch(missing,/usage-number[^>]*>0/);
}
const cash=renderCard({id:'openrouter',status:'ok',windows:[{id:'openrouter-account-credits',remaining:5.6,usedPercent:49}]});
assert.match(cash, /\$5\.60/);
assert.doesNotMatch(cash, /Next weekly reset|Weekly utilization|Current session/);
assert.match(renderCard({id:'claude',status:'loading',windows:[]}), /Loading/);
"""
        result = subprocess.run([shutil.which("node") or "node", "-e", script + checks], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_page_source_keeps_refresh_and_escape_contracts(self):
        page = PAGE.read_text(encoding="utf-8")
        self.assertIn("data-provider-id=", page)
        self.assertIn("function captureUiState", page)
        self.assertIn("function restoreUiState", page)
        self.assertIn("setInterval(load, 30000)", page)
        self.assertNotIn("esc(w.label)", page)
        self.assertIn("esc(c)", page)
        self.assertIn("Absolute allowance unavailable", page)
        self.assertIn('w.unit === "usd"', page)
        self.assertIn("openIds", page)
        self.assertIn("provider-dialog", page)
        self.assertIn("prefers-reduced-motion", page)
        self.assertIn("remaining-amount", page)
        self.assertIn("Account balance", page)
        self.assertIn("Flash allowance remaining", page)
        self.assertIn("5-hour credits remaining", page)
        self.assertIn("DeepSeek", page)
        self.assertIn("Current / 5-hour used", page)
        self.assertIn("Shared Gemini Models quota", page)
        self.assertIn("agy-gemini-5h", page)
        self.assertIn("Reset not reported", page)
        self.assertIn("Grok", page)
        self.assertIn("GLM", page)
        self.assertIn("Gemini Flash", page)
        self.assertIn("min-width: 720px", page)
        self.assertIn("stats.one", page)
        self.assertNotIn("function remainingBar", page)
        json_at = page.find("const data = await res.json();")
        capture_at = page.find("const uiState = captureUiState();")
        self.assertGreater(json_at, 0)
        self.assertGreater(capture_at, json_at)
        self.assertIn('indexOf("provider-") === 0', page)

    def test_details_open_state_survives_refresh_and_reorder(self):
        page = PAGE.read_text(encoding="utf-8").replace("</body>", INTERACT_SCRIPT + "</body>", 1)
        snaps = [
            {
                "generatedAt": "2026-09-10T10:00:00Z",
                "stale": False,
                "loading": False,
                "providers": [
                    _card("codex", "OpenAI Codex", 1, windows=_codex_windows(59, 26.5)),
                    _card("openrouter", "OpenRouter", 2),
                ],
            },
            {
                "generatedAt": "2026-09-10T10:00:30Z",
                "stale": False,
                "loading": False,
                "providers": [
                    _card("openrouter", "OpenRouter", 2),
                    _card("codex", "OpenAI Codex", 99, windows=_codex_windows(41, 10)),
                ],
            },
            {
                "generatedAt": "2026-09-10T10:01:00Z",
                "stale": False,
                "loading": False,
                "providers": [
                    _card("codex", "OpenAI Codex", 100, windows=_codex_windows(41, 10)),
                    _card("openrouter", "OpenRouter", 2),
                ],
            },
        ]

        def usage(state):
            idx = min(state["n"], len(snaps) - 1)
            state["n"] += 1
            return json.dumps(snaps[idx]).encode("utf-8"), "application/json"

        server, state = _serve(page, {
            "/api/usage": usage,
        })
        port = server.server_address[1]
        try:
            _run_chrome(f"http://127.0.0.1:{port}/", "/tmp/mud-chrome-details-refresh", virtual_time=False)
            deadline = time.time() + 2
            while state["result"] is None and time.time() < deadline:
                time.sleep(0.05)
        finally:
            server.shutdown()
            server.server_close()

        result = state["result"]
        self.assertIsNotNone(result, "browser harness did not POST a result")
        self.assertNotIn("error", result or {}, result)
        self.assertTrue(result["openAfterRefresh"], result)
        self.assertTrue(result["closedAfterRefresh"], result)
        self.assertTrue(result["advancedStillOpen"], result)
        self.assertTrue(result["focusInsideAfterRefresh"], result)
        self.assertTrue(result["backdropClosed"], result)
        self.assertTrue(result["spaceOpened"], result)
        page_src = PAGE.read_text(encoding="utf-8")
        self.assertIn("function focusTriggerCard", page_src)
        self.assertIn("focusTriggerCard()", page_src)
        self.assertEqual(result["reorderedFirst"], "codex", result)
        self.assertTrue(result["metricsChanged"], result)
        self.assertTrue(result["heroChanged"], result)
        self.assertTrue(result["stampChanged"], result)
        EVIDENCE.mkdir(exist_ok=True)
        (EVIDENCE / "details-refresh.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    def test_loading_error_unknown_and_hostile_labels(self):
        page = PAGE.read_text(encoding="utf-8")
        hostile = "<img src=x onerror=alert(1)>evil"
        snap = {
            "generatedAt": "2026-09-10T10:00:00Z",
            "stale": False,
            "loading": False,
            "providers": [
                _card(
                    "codex",
                    "<img src=x onerror=alert(1)>OpenAI",
                    1,
                    scope="<svg onload=alert(1)>scope",
                    windows=[{
                        "id": "codex-primary",
                        "label": "<svg onload=alert(1)>weekly",
                        "kind": "plan_allowance",
                        "unit": "percent",
                        "usedPercent": 40,
                        "remainingPercent": 60,
                        "percentOnly": True,
                        "resetsAt": "2026-09-15T03:52:26Z",
                    }],
                    models=[{"model": hostile, "totalTokens": 4}],
                    notes=["<b>note</b>"],
                ),
                _card("openrouter", "OpenRouter", None, status="loading", windows=[], metrics={}),
                _card("zai", "GLM", None, status="error", error="upstream failed", windows=[], metrics={}),
                _card(
                    "grok",
                    "Grok",
                    None,
                    windows=[{
                        "id": "grok-included-allowance",
                        "label": "Weekly included usage",
                        "kind": "plan_allowance",
                        "unit": "percent",
                        "used": None,
                        "total": None,
                        "remaining": None,
                        "usedPercent": None,
                        "remainingPercent": None,
                        "percentOnly": False,
                    }],
                    metrics={},
                ),
            ],
        }

        server, state = _serve(page, {
            "/harness": (STATES_HARNESS.encode("utf-8"), "text/html; charset=utf-8"),
            "/api/usage": (json.dumps(snap).encode("utf-8"), "application/json"),
        })
        port = server.server_address[1]
        try:
            _run_chrome(f"http://127.0.0.1:{port}/harness", "/tmp/mud-chrome-states", virtual_time=False)
            deadline = time.time() + 2
            while state["result"] is None and time.time() < deadline:
                time.sleep(0.05)
        finally:
            server.shutdown()
            server.server_close()

        result = state["result"]
        self.assertIsNotNone(result, "states harness did not POST a result")
        self.assertNotIn("error", result or {}, result)
        self.assertEqual(result["loadingHero"], "Loading", result)
        self.assertIn("Load", result["loadingStatus"], result)
        self.assertNotEqual(result["errorHero"], "0", result)
        self.assertIn(result["errorStatus"], ("Error", "Unavailable"), result)
        self.assertEqual(result["unknownHero"], "Unavailable", result)
        self.assertFalse(result["loadingIsZero"], result)
        self.assertFalse(result["errorIsZero"], result)
        self.assertFalse(result["unknownIsZero"], result)
        self.assertEqual(result["imgCount"], 0, result)
        self.assertTrue(result["dialogHasEscapedLabel"], result)
        self.assertTrue(result["dialogHasModel"], result)
        self.assertFalse(result["hasRawScriptTag"], result)
        (EVIDENCE / "redesign-states.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    def test_delayed_refresh_hero_escape_and_narrow_tables(self):
        page = PAGE.read_text(encoding="utf-8")
        amp_label = "Weekly & plan <b>not-bold</b>"
        amp_model = "cost & <img src=x>"
        base_windows = _codex_windows(59, 26.5)
        base_windows[0] = dict(base_windows[0], label=amp_label)
        snap0 = {
            "generatedAt": "2026-09-10T10:00:00Z",
            "stale": False,
            "loading": False,
            "providers": [
                _card(
                    "codex", "OpenAI Codex", 1, scope="ChatGPT account", windows=base_windows,
                    metrics={
                        "lifetimeTokens": 1,
                        "rateLimitResetCredits": [
                            {"title": "Full reset", "status": "available", "expiresAt": "2026-09-15T00:00:00Z"}
                        ],
                        "recentDailyTokens": [{"startDate": "2026-09-01", "tokens": 4}],
                    },
                    models=[{"model": amp_model, "totalTokens": 4}],
                ),
                _card("openrouter", "DeepSeek V4 Flash (OpenRouter)", 2, scope="OpenRouter account and key", windows=[{
                    "id": "openrouter-account-credits", "label": "OpenRouter account credits", "kind": "cash_balance",
                    "unit": "usd", "used": 3.078, "total": 11.0, "remaining": 7.922, "usedPercent": 28.0,
                    "remainingPercent": 72.0, "percentOnly": False,
                }, {
                    "id": "openrouter-usage_daily", "label": "Key spend today (UTC)", "kind": "cash_balance",
                    "unit": "usd", "used": 0.427, "total": None, "remaining": None,
                }]),
                _card("zai", "GLM 5.3 Flash (Z.ai Coding Plan)", 1, scope="Z.ai Coding Plan", windows=[{
                    "id": "rolling_5h", "label": "5-hour rolling credits (GLM Coding Plan)", "kind": "plan_allowance",
                    "unit": "credits", "used": 767, "total": 2000, "remaining": 1232, "usedPercent": 38,
                    "remainingPercent": 61.65, "resetsAt": "2026-09-10T11:11:36Z",
                }, {
                    "id": "weekly", "label": "Weekly credits (GLM Coding Plan)", "kind": "plan_allowance",
                    "unit": "credits", "used": 767, "total": 10000, "remaining": 9232, "usedPercent": 7,
                    "remainingPercent": 92.33, "resetsAt": "2026-09-17T05:59:17Z",
                }]),
                _card("grok", "Grok", 1, scope="Grok account (shared allowance)", windows=[{
                    "id": "grok-included-allowance", "label": "Weekly included usage", "kind": "plan_allowance",
                    "unit": "percent", "usedPercent": 40, "remainingPercent": 60, "percentOnly": True,
                    "resetsAt": "2026-09-14T00:06:12Z",
                }]),
                _card("gemini", "Gemini 3.8 Flash (agy / Antigravity)", 1, scope="agy / Antigravity account", windows=[{
                    "id": "gemini-gemini-3.8-flash-high", "label": "gemini-3.8-flash-high remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 0.7, "remainingPercent": 99.3,
                    "percentOnly": True, "resetsAt": "2026-09-10T11:51:31Z",
                }, {
                    "id": "agy-gemini-5h", "label": "Gemini Models: 5h Limit Remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 0.7, "remainingPercent": 99.3,
                    "percentOnly": True, "resetsAt": "2026-09-10T11:51:31Z",
                }, {
                    "id": "agy-gemini-weekly", "label": "Gemini Models: Weekly Limit Remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 1.6, "remainingPercent": 98.4,
                    "percentOnly": True,
                }]),
                _card("omniroute", "DeepSeek / OmniRoute local logs", 1, scope="Local OmniRoute logs (partial)",
                      windows=[], metrics={"requests": 443, "totalTokens": 2738723, "successRatePct": 54.4,
                                           "lastRequest": "2026-09-07T05:39:03.641Z"}),
            ],
        }
        unknown_or = _card("openrouter", "DeepSeek V4 Flash (OpenRouter)", 2, windows=[{
            "id": "openrouter-account-credits", "label": "OpenRouter account credits", "kind": "cash_balance",
            "unit": "usd", "used": None, "total": None, "remaining": None, "usedPercent": 28.0,
            "remainingPercent": 72.0, "percentOnly": False,
        }])
        snaps = [
            snap0,
            dict(snap0, generatedAt="2026-09-10T10:00:30Z"),
            dict(snap0, generatedAt="2026-09-10T10:01:00Z"),
            dict(snap0, generatedAt="2026-09-10T10:01:30Z"),
            {
                "generatedAt": "2026-09-10T10:02:00Z",
                "stale": False,
                "loading": False,
                "providers": [p for p in snap0["providers"] if p["id"] not in ("zai", "openrouter")] + [unknown_or],
            },
        ]

        def usage(state):
            n = state["n"]
            state["n"] += 1
            if n >= 1:
                deadline = time.time() + 8
                while not state.get("gate") and time.time() < deadline:
                    time.sleep(0.05)
                state["gate"] = False
            idx = min(n, len(snaps) - 1)
            return json.dumps(snaps[idx]).encode("utf-8"), "application/json"

        server, state = _serve(page, {
            "/harness": (POLISH_HARNESS.encode("utf-8"), "text/html; charset=utf-8"),
            "/api/usage": usage,
        })
        port = server.server_address[1]
        try:
            _run_chrome(f"http://127.0.0.1:{port}/harness", "/tmp/mud-chrome-polish", window="600,1400", virtual_time=False)
            deadline = time.time() + 2
            while state["result"] is None and time.time() < deadline:
                time.sleep(0.05)
        finally:
            server.shutdown()
            server.server_close()

        result = state["result"]
        self.assertIsNotNone(result, "polish harness did not POST a result")
        self.assertNotIn("error", result or {}, result)
        self.assertRegex(result.get("openrouterHero") or "", r"\$7[.,]92")
        self.assertEqual(result.get("openrouterLabel"), "Account balance · USD")
        self.assertEqual(result.get("geminiLabel"), "Current session / 5-hour")
        self.assertIn("Shared Gemini Models quota", result.get("geminiSub") or "")
        self.assertEqual(result.get("gemini5hUsed"), "0.7% used")
        self.assertIn("IST", result.get("gemini5hReset") or "")
        self.assertNotIn(":31", result.get("gemini5hReset") or "")
        self.assertEqual(result.get("geminiWeekUsed"), "1.6%")
        self.assertIn("not reported", (result.get("geminiWeekReset") or "").lower())
        self.assertEqual(result.get("glmLabel"), "Current session / 5-hour")
        self.assertEqual(result.get("glmExtra"), "Weekly utilization")
        self.assertEqual(result.get("glm5hUsed"), "38% used")
        self.assertEqual(result.get("glmWeekUsed"), "7%")
        self.assertIn("IST", result.get("glm5hReset") or "")
        self.assertIn("IST", result.get("glmWeekReset") or "")
        self.assertRegex(result.get("glmWeekReset") or "", r"17")
        self.assertEqual(result.get("codexLabel"), "Weekly utilization")
        self.assertEqual(result.get("grokLabel"), "Weekly utilization")
        self.assertEqual(result.get("openrouterTitle"), "DeepSeek")
        self.assertEqual(result.get("grokTitle"), "Grok")
        self.assertEqual(result.get("glmTitle"), "GLM")
        self.assertEqual(result.get("geminiTitle"), "Gemini Flash")
        self.assertFalse(result.get("cardHasBar"), result)
        self.assertTrue(result.get("openrouterBalanceOnly"), result)
        self.assertFalse(result.get("overviewHasAbsoluteProse"), result)
        self.assertTrue(result.get("dialogHasAbsoluteProse"), result)
        self.assertEqual(result.get("ampWindowText"), amp_label, result)
        self.assertEqual(result.get("ampModelText"), amp_model, result)
        self.assertFalse(result.get("ampInjected"), result)
        self.assertFalse(result.get("ampVisibleEntities"), result)
        self.assertIn("Rate-limit reset credits", result.get("metricHeadings") or "")
        self.assertIn("Recent daily tokens", result.get("metricHeadings") or "")
        self.assertIn("Expires (IST)", result.get("metricHeadings") or "")
        self.assertTrue(result.get("closedStayedClosed"), result)
        self.assertEqual(result.get("activeAfterSwitch"), "GLM", result)
        self.assertTrue(result.get("switchStayedOpen"), result)
        self.assertEqual(result.get("focusAfterRefresh"), "provider-codex", result)
        self.assertTrue(result.get("dialogClosedAfterGone"), result)
        self.assertTrue((result.get("focusAfterGone") or "").startswith("provider-") or result.get("focusAfterGone") == "page-title", result)
        self.assertEqual(result.get("unknownOpenrouterHero"), "Unavailable", result)
        self.assertGreaterEqual(float(str(result.get("tableMinPx") or 0)), 720, result)
        self.assertLessEqual(result.get("remainingLines") or 99, 1, result)
        self.assertLessEqual(result.get("usedLines") or 99, 1, result)
        self.assertLessEqual(result.get("windowLines") or 99, 2, result)
        self.assertTrue(result.get("pageWithinViewport"), result)
        (EVIDENCE / "redesign-polish.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    def test_paired_used_windows_and_deepseek_label(self):
        page = PAGE.read_text(encoding="utf-8")
        snap = {
            "generatedAt": "2026-09-10T10:54:57Z",
            "stale": False,
            "loading": False,
            "providers": [
                _card("openrouter", "DeepSeek", 1, scope="OpenRouter account and key", windows=[{
                    "id": "openrouter-account-credits", "label": "OpenRouter account credits", "kind": "cash_balance",
                    "unit": "usd", "used": 3.078, "total": 11.0, "remaining": 7.922, "usedPercent": 28.0,
                    "remainingPercent": 72.0, "percentOnly": False,
                }]),
                _card("zai", "GLM 5.3 Flash (Z.ai Coding Plan)", 1, scope="Z.ai Coding Plan", windows=[{
                    "id": "rolling_5h", "label": "5-hour rolling credits (GLM Coding Plan)", "kind": "plan_allowance",
                    "unit": "credits", "used": 767, "total": 2000, "remaining": 1232, "usedPercent": 38,
                    "remainingPercent": 61.65, "resetsAt": "2026-09-10T11:11:36Z",
                }, {
                    "id": "weekly", "label": "Weekly credits (GLM Coding Plan)", "kind": "plan_allowance",
                    "unit": "credits", "used": 767, "total": 10000, "remaining": 9232, "usedPercent": 7,
                    "remainingPercent": 92.33, "resetsAt": "2026-09-17T05:59:17Z",
                }]),
                _card("gemini", "Gemini 3.8 Flash (agy / Antigravity)", 1, scope="agy / Antigravity account", windows=[{
                    "id": "gemini-gemini-3.8-flash-high", "label": "gemini-3.8-flash-high remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 0.7, "remainingPercent": 99.3,
                    "percentOnly": True, "resetsAt": "2026-09-10T11:51:31Z",
                }, {
                    "id": "agy-gemini-5h", "label": "Gemini Models: 5h Limit Remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 0.7, "remainingPercent": 99.3,
                    "percentOnly": True, "resetsAt": "2026-09-10T11:51:31Z",
                }, {
                    "id": "agy-gemini-weekly", "label": "Gemini Models: Weekly Limit Remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 1.6, "remainingPercent": 98.4,
                    "percentOnly": True, "resetsAt": "2026-09-14T05:29:17Z",
                }]),
            ],
        }
        server, state = _serve(page, {
            "/harness": (PAIRED_HARNESS.encode("utf-8"), "text/html; charset=utf-8"),
            "/api/usage": (json.dumps(snap).encode("utf-8"), "application/json"),
        })
        port = server.server_address[1]
        try:
            _run_chrome(f"http://127.0.0.1:{port}/harness", "/tmp/mud-chrome-paired", window="1100,1400", virtual_time=False)
            deadline = time.time() + 2
            while state["result"] is None and time.time() < deadline:
                time.sleep(0.05)
        finally:
            server.shutdown()
            server.server_close()
        result = state["result"]
        self.assertIsNotNone(result, "paired harness did not POST a result")
        self.assertNotIn("error", result or {}, result)
        self.assertEqual(result.get("deepseekTitle"), "DeepSeek")
        self.assertEqual(result.get("gemini5hUsed"), "0.7% used")
        self.assertEqual(result.get("geminiWeekUsed"), "1.6%")
        self.assertIn("IST", result.get("gemini5hReset") or "")
        self.assertNotIn(":31", result.get("gemini5hReset") or "")
        self.assertRegex(result.get("geminiWeekReset") or "", r"14")
        self.assertIn("IST", result.get("geminiWeekReset") or "")
        self.assertIn("Shared Gemini Models quota", result.get("geminiNote") or "")
        self.assertIn("IST", result.get("geminiTz") or "")
        self.assertEqual(result.get("glm5hUsed"), "38% used")
        self.assertEqual(result.get("glmWeekUsed"), "7%")
        self.assertIn("IST", result.get("glm5hReset") or "")
        self.assertNotIn(":36", result.get("glm5hReset") or "")
        self.assertRegex(result.get("glmWeekReset") or "", r"17")
        self.assertIn("IST", result.get("glmWeekReset") or "")
        self.assertTrue(result.get("dialogHasFlashHigh"), result)
        self.assertTrue(result.get("dialogHasIst"), result)
        self.assertTrue(result.get("dialogHasUtc"), result)
        self.assertTrue(result.get("dialogHasShared"), result)


class ScreenshotTests(unittest.TestCase):
    def test_light_dark_desktop_narrow_screenshots(self):
        page = PAGE.read_text(encoding="utf-8")
        snap = {
            "generatedAt": "2026-09-10T10:54:57Z",
            "stale": False,
            "loading": False,
            "providers": [
                _card("codex", "OpenAI Codex", 21934592286, scope="ChatGPT account", windows=_codex_windows(59, 26.502643),
                      metrics={"lifetimeTokens": 21934592286, "planType": "pro", "rateLimitResetCreditsAvailable": 3}),
                _card("openrouter", "DeepSeek V4 Flash (OpenRouter)", 1, scope="OpenRouter account and key", windows=[{
                    "id": "openrouter-account-credits", "label": "OpenRouter account credits", "kind": "cash_balance",
                    "unit": "usd", "used": 3.078, "total": 11.0, "remaining": 7.922, "usedPercent": 28.0,
                    "remainingPercent": 72.0, "percentOnly": False,
                }, {
                    "id": "openrouter-usage_daily", "label": "Key spend today (UTC)", "kind": "cash_balance",
                    "unit": "usd", "used": 0.427, "total": None, "remaining": None,
                }]),
                _card("zai", "GLM 5.3 Flash (Z.ai Coding Plan)", 1, scope="Z.ai Coding Plan", windows=[{
                    "id": "rolling_5h", "label": "5-hour rolling credits (GLM Coding Plan)", "kind": "plan_allowance",
                    "unit": "credits", "used": 767, "total": 2000, "remaining": 1232, "usedPercent": 38,
                    "remainingPercent": 61.65, "resetsAt": "2026-09-10T11:11:36Z",
                }, {
                    "id": "weekly", "label": "Weekly credits (GLM Coding Plan)", "kind": "plan_allowance",
                    "unit": "credits", "used": 767, "total": 10000, "remaining": 9232, "usedPercent": 7,
                    "remainingPercent": 92.33, "resetsAt": "2026-09-17T05:59:17Z",
                }]),
                _card("grok", "Grok", 1, scope="Grok account (shared allowance)", windows=[{
                    "id": "grok-included-allowance", "label": "Weekly included usage", "kind": "plan_allowance",
                    "unit": "percent", "usedPercent": 40, "remainingPercent": 60, "percentOnly": True,
                    "resetsAt": "2026-09-14T00:06:12Z",
                }, {
                    "id": "grok-prepaid", "label": "Prepaid credits", "kind": "cash_balance", "unit": "usd",
                    "remaining": 0.0, "remainingOnly": True,
                }]),
                _card("gemini", "Gemini 3.8 Flash (agy / Antigravity)", 1, scope="agy / Antigravity account", windows=[{
                    "id": "gemini-gemini-3.8-flash-high", "label": "gemini-3.8-flash-high remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 0.7, "remainingPercent": 99.3,
                    "percentOnly": True, "resetsAt": "2026-09-10T11:51:31Z",
                }, {
                    "id": "agy-gemini-5h", "label": "Gemini Models: 5h Limit Remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 0.7, "remainingPercent": 99.3,
                    "percentOnly": True, "resetsAt": "2026-09-10T11:51:31Z",
                }, {
                    "id": "agy-gemini-weekly", "label": "Gemini Models: Weekly Limit Remaining",
                    "kind": "plan_allowance", "unit": "percent", "usedPercent": 1.6, "remainingPercent": 98.4,
                    "percentOnly": True, "resetsAt": "2026-09-14T05:29:17Z",
                }]),
                _card("omniroute", "DeepSeek / OmniRoute local logs", 1, scope="Local OmniRoute logs (partial)",
                      windows=[], metrics={"requests": 443, "totalTokens": 2738723, "successRatePct": 54.4,
                                           "lastRequest": "2026-09-07T05:39:03.641Z"}),
            ],
        }
        EVIDENCE.mkdir(exist_ok=True)
        shots = [
            ("light", 1100, 1100, EVIDENCE / "redesign-light-1100.png", "0"),
            ("dark", 1100, 1100, EVIDENCE / "redesign-dark-1100.png", "0"),
            ("dark", 577, 1100, EVIDENCE / "redesign-dark-577.png", "0"),
            ("light", 577, 1200, EVIDENCE / "redesign-dialog-577.png", "1"),
            ("light", 1100, 1100, EVIDENCE / "redesign-dialog-1100.png", "1"),
        ]
        for theme, width, height, dest, open_dialog in shots:
            harness = (
                THEME_HARNESS.replace("THEME", theme)
                .replace("WIDTH", str(width))
                .replace("HEIGHT", str(height))
                .replace('"OPEN" === "1"', f'"{open_dialog}" === "1"')
            )
            server, _state = _serve(page, {
                "/harness": (harness.encode("utf-8"), "text/html; charset=utf-8"),
                "/api/usage": (json.dumps(snap).encode("utf-8"), "application/json"),
            })
            port = server.server_address[1]
            profile = Path(f"/tmp/mud-chrome-shot-{theme}-{width}")
            try:
                extra = [f"--screenshot={dest}"]
                _run_chrome(f"http://127.0.0.1:{port}/harness", profile, window=f"{width},{height}", extra=extra)
            finally:
                server.shutdown()
                server.server_close()
            self.assertTrue(dest.is_file() and dest.stat().st_size > 1000, f"missing screenshot {dest}")


if __name__ == "__main__":
    unittest.main()
