#!/usr/bin/env node
/**
 * UI smoke run — opens every page of the LOCAL web app in a headless browser,
 * flags obvious breakage and saves one screenshot per route.
 *
 * Read-only by construction: it only navigates (GET). Non-GET requests to /api
 * are aborted at the network layer and counted as failures, except the POSTs in
 * READ_ONLY_POSTS below. It never clicks anything.
 *
 * A route FAILS on any of:
 *   - an uncaught page error
 *   - a console.error (minus CONSOLE_IGNORE)
 *   - an /api response with status >= 500, or a 4xx not in API_4XX_IGNORE
 *   - a blocked (non-GET, non-allowlisted) /api request
 *   - a blank root / empty <main> (no error boundary exists, so a render crash blanks it)
 *   - the login page instead of the app
 *   - a loading indicator ("Loading…", "加载中", spinner) still visible after the wait
 *
 * The screenshots show the owner's REAL data. They go to output/ui-smoke/<timestamp>/
 * at the repo root, which is gitignored (`output/`). Never copy them anywhere tracked.
 *
 * Usage (servers must be running — `./dev.sh start`; `./dev.sh smoke` wraps this):
 *   node ux-command-center/scripts/ui-smoke.mjs [--base-url URL] [--only /route[,/route]]
 *                                               [--lang en|zh] [--theme day|night] [--currency CNY|USD] [--timeout-ms 15000]
 *
 * --currency USD (Program DCY WS-6, use-money.md U11.3) stays read-only: the browser route handler appends
 * `currency=USD` to every GET /api/ URL and answers GET /api/settings/reporting-currency itself with a USD
 * body. No PUT is ever sent, so the owner's stored reporting currency is never touched.
 *
 * Browser dependency: `playwright` is a pinned dev dependency (BACKLOG B10, 2026-12-17), so
 * `npm ci` provides it; $PW overrides it, and the npx cache (~/.npm/_npx/<hash>/node_modules/playwright)
 * is the last resort. The browser is Playwright's own
 * revision if installed, else the newest cached ~/Library/Caches/ms-playwright
 * build, else system Chrome (channel 'chrome', as capture.mjs uses). Override with
 * PW_EXECUTABLE=<path> or PW_CHANNEL=chrome.
 *
 * Auth: locally the backend runs without UIS_AUTH_TOKEN, so BearerTokenMiddleware
 * passes every request. The frontend still shows <LoginPage> until localStorage has
 * 'uis-auth-token', so a placeholder (not a secret) is set. If the backend does
 * require auth, set UIS_SMOKE_TOKEN to a valid token (`<password>.<version>`).
 *
 * Exit: 0 all routes pass, 1 any failure, 2 setup error.
 */
import { createRequire } from 'node:module';
import { readFileSync, readdirSync, existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { homedir } from 'node:os';

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const REPO = resolve(FRONTEND, '..');

// -- Routes -------------------------------------------------------------------
// Every <Route path> in App.tsx except REDIRECT_ROUTES. checkRouteCoverage() fails the run if App.tsx or the
// Layout nav declares a path that is missing here, so a new page cannot be skipped.
const ROUTES = [
  '/', '/risk', '/performance', '/wealth', '/compass', '/audit',
  '/taxonomy', '/risk-profiles', '/transactions', '/import', '/asset-class-audit',
  '/asset-audit', '/asset-case-file', '/tier-audit', '/classification-rules',
  '/balance-sheet', '/income-expense', '/analytics', '/market-sentiment',
  '/advisor/brief', '/advisor/strategy', '/advisor/decisions', '/advisor/reviews', '/advisor/lessons',
  '/settings', '/ai-models', '/ai-prompts', '/data-sources', '/valuation',
  '/cash-flow-classification', '/monthly-attribution',
];

// <Route path>s that only redirect (<Navigate>): declared in App.tsx, never smoked.
// Program RVW WS-8: the four retired AI Advisors pages redirect to the page/tab that absorbed them.
const REDIRECT_ROUTES = ['/ai-advisor', '/advisor/memos', '/verify', '/decisions', '/value-trap-reviews', '/strategy'];

// Extra runs for a page's non-default tab, selected with `?tab=<id>` (the AI Advisors
// pages, useTabParam). Each one's path must be in ROUTES; it gets its own screenshot.
const TAB_ROUTES = [
  '/compass?tab=monthly-check',
  '/advisor/brief?tab=analyze',
  '/advisor/strategy?tab=alignment',
  '/advisor/strategy?tab=watch-desk',
  '/advisor/decisions?tab=awaiting-verdict',
  '/advisor/decisions?tab=record-trade',
  '/advisor/reviews?tab=loss-reviews',
  '/advisor/reviews?tab=valuation-reviews',
  '/advisor/lessons?tab=mistakes',
];
const ALL_RUNS = [...ROUTES, ...TAB_ROUTES];

// -- Allow-lists (keep short; each entry needs a reason) -----------------------

// Non-GET /api calls a page makes on load that only READ. Anything else is aborted.
// Each entry: [method, path regex (after /api), why it is a read].
const READ_ONLY_POSTS = [
  // Empty: a full run on 2026-11-14 needed no exception. Add only noise you observed.
];

// console.error text that is known noise, not a page defect. [regex, why].
const CONSOLE_IGNORE = [
  // Empty: a full run on 2026-11-14 needed no exception. Add only noise you observed.
];

// /api 4xx responses that are expected. [status, path regex, why].
const API_4XX_IGNORE = [
  // Empty: a full run on 2026-11-14 needed no exception. Add only noise you observed.
];

// -- CLI ------------------------------------------------------------------------
function parseArgs(argv) {
  const opts = { baseUrl: 'http://localhost:5003', only: null, lang: 'en', theme: 'day', currency: 'CNY', timeoutMs: 15000 };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => {
      const v = argv[++i];
      if (v === undefined) die(`${a} needs a value`);
      return v;
    };
    if (a === '--base-url') opts.baseUrl = next().replace(/\/$/, '');
    else if (a === '--only') opts.only = next().split(',').map((r) => (r.startsWith('/') ? r : `/${r}`));
    else if (a === '--lang') opts.lang = next();
    else if (a === '--theme') opts.theme = next();
    else if (a === '--currency') opts.currency = next().toUpperCase();
    else if (a === '--timeout-ms') opts.timeoutMs = Number(next());
    else if (a === '-h' || a === '--help') {
      console.log('node ux-command-center/scripts/ui-smoke.mjs [--base-url URL] [--only /a,/b] [--lang en|zh] [--theme day|night] [--currency CNY|USD] [--timeout-ms N]');
      process.exit(0);
    } else die(`unknown argument: ${a}`);
  }
  if (!['en', 'zh'].includes(opts.lang)) die('--lang must be en or zh');
  if (!['day', 'night'].includes(opts.theme)) die('--theme must be day or night');
  if (!['CNY', 'USD'].includes(opts.currency)) die('--currency must be CNY or USD');
  if (opts.only) {
    const unknown = opts.only.filter((r) => !ALL_RUNS.includes(r));
    if (unknown.length) die(`--only: not a known route: ${unknown.join(', ')}`);
  }
  return opts;
}

function die(msg) {
  console.error(`ui-smoke: ${msg}`);
  process.exit(2);
}

// -- Route coverage check -----------------------------------------------------
function checkRouteCoverage() {
  const app = readFileSync(join(FRONTEND, 'App.tsx'), 'utf8');
  const layout = readFileSync(join(FRONTEND, 'components', 'Layout.tsx'), 'utf8');
  const routerPaths = [...app.matchAll(/<Route\s+[^>]*path="([^"]+)"/g)].map((m) => m[1]);
  const navPaths = [...layout.matchAll(/\bpath:\s*'([^']+)'/g)].map((m) => m[1]);
  if (routerPaths.length === 0) return ['could not parse any <Route path> from App.tsx'];
  const problems = [];
  for (const p of routerPaths) if (!ROUTES.includes(p) && !REDIRECT_ROUTES.includes(p)) problems.push(`App.tsx route ${p} is missing from ROUTES in ui-smoke.mjs`);
  for (const p of REDIRECT_ROUTES) if (!routerPaths.includes(p)) problems.push(`REDIRECT_ROUTES entry ${p} is no longer a route in App.tsx`);
  for (const r of TAB_ROUTES) if (!ROUTES.includes(r.split('?')[0])) problems.push(`TAB_ROUTES entry ${r} is not on a path in ROUTES`);
  for (const p of navPaths) if (!ROUTES.includes(p)) problems.push(`Layout nav path ${p} is missing from ROUTES in ui-smoke.mjs`);
  for (const p of ROUTES) if (!routerPaths.includes(p)) problems.push(`ROUTES entry ${p} is no longer a route in App.tsx`);
  return problems;
}

// -- Playwright + browser resolution --------------------------------------------
function resolvePlaywright() {
  const require = createRequire(import.meta.url);
  const candidates = [];
  if (process.env.PW) candidates.push(process.env.PW);
  candidates.push('playwright');
  const npx = join(homedir(), '.npm', '_npx');
  if (existsSync(npx)) {
    for (const h of readdirSync(npx)) {
      const p = join(npx, h, 'node_modules', 'playwright');
      if (existsSync(join(p, 'package.json'))) candidates.push(p);
    }
  }
  for (const c of candidates) {
    try {
      const mod = require(c);
      if (mod?.chromium) return { chromium: mod.chromium, from: c === 'playwright' ? require.resolve('playwright') : c };
    } catch { /* try next */ }
  }
  die('Playwright not found. It is a pinned dev dependency: run `npm ci` in ux-command-center (then `npx playwright install chromium-headless-shell` once if no browser is cached), or set PW=<path to node_modules/playwright>.');
}

function cachedChromiumExecutables() {
  const cache = process.env.PLAYWRIGHT_BROWSERS_PATH || join(homedir(), 'Library', 'Caches', 'ms-playwright');
  if (!existsSync(cache)) return [];
  const rel = {
    chromium_headless_shell: ['chrome-headless-shell-mac-arm64/chrome-headless-shell', 'chrome-headless-shell-mac-x64/chrome-headless-shell', 'chrome-headless-shell-linux64/chrome-headless-shell'],
    chromium: ['chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing', 'chrome-mac/Chromium.app/Contents/MacOS/Chromium', 'chrome-linux/chrome', 'chrome-linux64/chrome'],
  };
  const out = [];
  for (const kind of ['chromium_headless_shell', 'chromium']) {
    const dirs = readdirSync(cache)
      .filter((d) => d.startsWith(`${kind}-`) && /-\d+$/.test(d))
      .sort((a, b) => Number(b.split('-').pop()) - Number(a.split('-').pop()));
    for (const d of dirs) for (const r of rel[kind]) {
      const p = join(cache, d, r);
      if (existsSync(p)) out.push(p);
    }
  }
  return out;
}

async function launchBrowser(chromium) {
  const attempts = [];
  if (process.env.PW_EXECUTABLE) attempts.push({ label: process.env.PW_EXECUTABLE, opts: { executablePath: process.env.PW_EXECUTABLE } });
  if (process.env.PW_CHANNEL) attempts.push({ label: `channel ${process.env.PW_CHANNEL}`, opts: { channel: process.env.PW_CHANNEL } });
  attempts.push({ label: 'playwright bundled revision', opts: {} });
  for (const p of cachedChromiumExecutables()) attempts.push({ label: p.replace(homedir(), '~'), opts: { executablePath: p } });
  attempts.push({ label: 'channel chrome (system Chrome)', opts: { channel: 'chrome' } });
  const errors = [];
  for (const a of attempts) {
    try {
      const browser = await chromium.launch({ headless: true, ...a.opts });
      return { browser, label: a.label };
    } catch (e) {
      errors.push(`${a.label}: ${String(e.message).split('\n')[0]}`);
    }
  }
  die(`no browser could be launched:\n  ${errors.join('\n  ')}`);
}

// -- Auth -----------------------------------------------------------------------
async function resolveToken(baseUrl) {
  if (process.env.UIS_SMOKE_TOKEN) return { token: process.env.UIS_SMOKE_TOKEN, mode: 'UIS_SMOKE_TOKEN from environment' };
  // Probe an authenticated read endpoint without a token.
  let status;
  try {
    status = (await fetch(`${baseUrl}/api/dashboard/kpi`)).status;
  } catch (e) {
    die(`cannot reach ${baseUrl} (${e.message}). Start the servers: ./dev.sh start`);
  }
  if (status === 401) die('backend requires auth (UIS_AUTH_TOKEN is set on it). Export UIS_SMOKE_TOKEN=<password>.<version> and retry.');
  // Not a credential: the backend has auth off, the frontend only checks the key exists.
  return { token: 'local-dev-no-auth', mode: `backend auth off (probe status ${status}); placeholder token` };
}

// -- Per-route checks (run in the page) -----------------------------------------
function inPageInspect() {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity) > 0;
  };
  const root = document.getElementById('root');
  const rootText = (root?.innerText || '').trim();
  const main = document.querySelector('main');
  const mainText = (main?.innerText || '').trim();
  const loginWall = !!document.querySelector('input[type="password"]') && !main;
  const loading = [];
  const LOADING_RE = /^(Loading\b|加载中|正在加载)|加载中[.…]*$/i;
  for (const el of document.querySelectorAll('body *')) {
    if (el.children.length > 2) continue;
    const t = (el.innerText || '').trim();
    if (!t || t.length > 80 || !LOADING_RE.test(t) || !visible(el)) continue;
    // Report the innermost match only.
    if ([...el.querySelectorAll('*')].some((c) => LOADING_RE.test((c.innerText || '').trim()))) continue;
    loading.push(`text "${t}"`);
  }
  for (const el of document.querySelectorAll('body *')) {
    const s = getComputedStyle(el);
    if (!/spin/i.test(s.animationName) || s.animationPlayState === 'paused' || !visible(el)) continue;
    const ctx = (el.parentElement?.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 60);
    loading.push(`spinner <${el.tagName.toLowerCase()}> near "${ctx}"`);
  }
  // Money signs in the visible text of <main> and the "—" figures that carry a reason (title, aria-label,
  // data-reason or an info button beside them): advisory counts, see use-money.md U11.3.
  const mainEl = main || document.body;
  const mainTextAll = mainEl.innerText || '';
  const dashesWithReason = [...mainEl.querySelectorAll('*')].filter((el) => {
    if (!visible(el)) return false;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    if (own !== '—') return false;
    return !!(el.getAttribute('title') || el.getAttribute('aria-label') || el.hasAttribute('data-reason') || el.querySelector('[aria-label]'));
  }).length;
  return {
    yuanCount: (mainTextAll.match(/¥/g) || []).length,
    dollarCount: (mainTextAll.match(/\$/g) || []).length,
    dashesWithReason,
    rootTextLen: rootText.length,
    mainTextLen: mainText.length,
    hasMain: !!main,
    loginWall,
    loading: [...new Set(loading)].slice(0, 5),
    // Content scrolls inside <main> or a page's own overflow container, not the document:
    // the tallest scroll container outside the sidebar (plus its offset) is the height a full capture needs.
    mainScrollHeight: Math.max(0, ...[...document.querySelectorAll('body *')]
      .filter((el) => !el.closest('aside') && /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight)
      .map((el) => el.scrollHeight + el.getBoundingClientRect().top)),
    docScrollHeight: document.documentElement.scrollHeight,
  };
}

// -- Run one route ----------------------------------------------------------------
async function runRoute(context, opts, route, outDir, attempt = 1) {
  const page = await context.newPage();
  const res = { route, status: 'PASS', reasons: [], notes: [], apiCalls: 0, screenshot: null, ms: 0 };
  const consoleErrors = [];
  const pageErrors = [];
  const apiFailures = [];
  const blocked = [];
  const t0 = Date.now();

  page.on('pageerror', (e) => pageErrors.push(String(e.message).split('\n')[0].slice(0, 300)));
  page.on('console', (m) => {
    if (m.type() !== 'error') return;
    const text = m.text().slice(0, 300);
    if (CONSOLE_IGNORE.some(([re]) => re.test(text))) return;
    // "Failed to load resource" carries no URL in its text; the location has it.
    const url = m.location()?.url;
    consoleErrors.push(url && !text.includes(url) ? `${text} [${url.replace(opts.baseUrl, '')}]` : text);
  });
  page.on('response', (r) => {
    const u = new URL(r.url());
    if (!u.pathname.startsWith('/api/')) return;
    res.apiCalls++;
    const s = r.status();
    const path = u.pathname.slice(4);
    if (s >= 500) apiFailures.push(`${r.request().method()} ${u.pathname} -> ${s}`);
    else if (s >= 400 && !API_4XX_IGNORE.some(([st, re]) => st === s && re.test(path))) apiFailures.push(`${r.request().method()} ${u.pathname} -> ${s}`);
  });
  await page.route('**/api/**', (r) => {
    const req = r.request();
    const method = req.method();
    if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') {
      if (opts.currency === 'USD' && method === 'GET') {
        const u = new URL(req.url());
        if (u.pathname === '/api/settings/reporting-currency') {
          return r.fulfill({
            status: 200, contentType: 'application/json',
            body: JSON.stringify({ reporting_currency: 'USD', stored: 'USD', requested_from: 'profile', supported: ['CNY', 'USD'], usd_rate_available: true }),
          });
        }
        if (!u.searchParams.has('currency')) {
          u.searchParams.set('currency', 'USD');
          return r.continue({ url: u.toString() });
        }
      }
      return r.continue();
    }
    const path = new URL(req.url()).pathname.slice(4);
    if (READ_ONLY_POSTS.some(([m, re]) => m === method && re.test(path))) return r.continue();
    blocked.push(`${method} /api${path}`);
    return r.abort('blockedbyclient');
  });

  try {
    await page.goto(`${opts.baseUrl}${route}`, { waitUntil: 'domcontentloaded', timeout: opts.timeoutMs });
    try {
      await page.waitForLoadState('networkidle', { timeout: opts.timeoutMs });
    } catch {
      res.notes.push(`network not idle after ${opts.timeoutMs} ms`);
    }
    // Let React commit the last responses (charts, lazy chunks).
    await page.waitForTimeout(500);
    const info = await page.evaluate(inPageInspect);
    res.info = info;
    res.money = { yuan: info.yuanCount, dollar: info.dollarCount, dashesWithReason: info.dashesWithReason };

    if (info.loginWall) res.reasons.push('login page shown instead of the app');
    else if (info.rootTextLen < 20) res.reasons.push(`blank root (#root text ${info.rootTextLen} chars)`);
    else if (!info.hasMain || info.mainTextLen < 20) res.reasons.push(`empty page content (<main> text ${info.mainTextLen} chars)`);
    for (const l of info.loading) res.reasons.push(`still loading: ${l}`);

    // Screenshot: content scrolls inside <main>, so grow the viewport to its height.
    const h = Math.min(Math.max(900, info.mainScrollHeight, info.docScrollHeight), 16000);
    await page.setViewportSize({ width: 1440, height: h });
    await page.waitForTimeout(300);
    const file = join(outDir, `${route === '/' ? 'dashboard' : route.slice(1).replace(/[/?=&]/g, '_')}.png`);
    await page.screenshot({ path: file, fullPage: true });
    res.screenshot = file;
  } catch (e) {
    res.reasons.push(`navigation error: ${String(e.message).split('\n')[0]}`);
  }

  // Most specific evidence first: the table shows reasons[0].
  res.reasons.unshift(
    ...apiFailures.map((e) => `api: ${e}`),
    ...blocked.map((e) => `blocked non-GET: ${e}`),
    ...pageErrors.map((e) => `page error: ${e}`),
  );
  for (const e of consoleErrors) res.reasons.push(`console.error: ${e}`);
  res.ms = Date.now() - t0;
  await page.close();

  // The backend may hot-reload (uvicorn --reload) mid-run: retry once before failing.
  if (res.reasons.length && attempt === 1) {
    const retry = await runRoute(context, opts, route, outDir, 2);
    // Keep the first attempt's evidence: a failure that clears on retry is still worth a look.
    retry.notes.unshift(...res.reasons.map((r) => `attempt 1: ${r}`));
    if (retry.status === 'PASS') retry.status = 'FLAKY';
    return retry;
  }
  if (res.reasons.length) res.status = 'FAIL';
  return res;
}

// -- Main -------------------------------------------------------------------------
async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const coverage = checkRouteCoverage();

  const stamp = new Date().toISOString().replace(/[:.]/g, '-').replace(/-\d{3}Z$/, 'Z');
  const outDir = join(REPO, 'output', 'ui-smoke', stamp);
  mkdirSync(outDir, { recursive: true });

  const { chromium, from } = resolvePlaywright();
  const { token, mode } = await resolveToken(opts.baseUrl);
  const { browser, label } = await launchBrowser(chromium);
  console.log(`ui-smoke: playwright ${from.replace(homedir(), '~')}`);
  console.log(`ui-smoke: browser    ${label}`);
  console.log(`ui-smoke: auth       ${mode}`);
  console.log(`ui-smoke: output     ${outDir}`);
  console.log(`ui-smoke: currency   ${opts.currency}${opts.currency === 'USD' ? ' (request interception, GET only; the profile is never written)' : ''}`);

  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const lang = opts.lang === 'zh' ? 'zh-CN' : 'en';
  await context.addInitScript(([tok, l, theme]) => {
    localStorage.setItem('uis-auth-token', tok);
    localStorage.setItem('uis-lang', l);
    localStorage.setItem('uis-theme', theme);  // src/theme/theme.ts THEME_STORAGE_KEY
    localStorage.setItem('uis-demo-mode', 'false');
  }, [token, lang, opts.theme]);

  const routes = opts.only || ALL_RUNS;
  const results = [];
  const started = Date.now();
  for (const route of routes) {
    const r = await runRoute(context, opts, route, outDir);
    results.push(r);
    process.stdout.write(`  ${{ PASS: 'ok   ', FLAKY: 'flaky', FAIL: 'FAIL ' }[r.status]} ${route} (${(r.ms / 1000).toFixed(1)}s)\n`);
  }
  await browser.close();
  const totalMs = Date.now() - started;

  const failed = results.filter((r) => r.status === 'FAIL');
  const flaky = results.filter((r) => r.status === 'FLAKY');
  const report = {
    generated_at: new Date().toISOString(),
    base_url: opts.baseUrl,
    lang,
    theme: opts.theme,
    currency: opts.currency,
    browser: label,
    auth_mode: mode,
    total_ms: totalMs,
    route_coverage_problems: coverage,
    summary: { routes: results.length, passed: results.length - failed.length - flaky.length, flaky: flaky.length, failed: failed.length },
    results: results.map(({ info, ...r }) => ({ ...r, screenshot: r.screenshot && r.screenshot.replace(`${REPO}/`, '') })),
  };
  writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));

  // Summary table
  const w = Math.max(...results.map((r) => r.route.length), 5);
  console.log('');
  console.log(`${'ROUTE'.padEnd(w)}  RESULT  TIME   API  ¥/$/—tip  REASON`);
  console.log(`${'-'.repeat(w)}  ------  -----  ---  --------  ${'-'.repeat(50)}`);
  for (const r of results) {
    const first = r.reasons[0] || r.notes[0] || '';
    const more = r.reasons.length > 1 ? ` (+${r.reasons.length - 1} more)` : '';
    console.log(`${r.route.padEnd(w)}  ${r.status.padEnd(6)}  ${(r.ms / 1000).toFixed(1).padStart(4)}s  ${String(r.apiCalls).padStart(3)}  ${(r.money ? `${r.money.yuan}/${r.money.dollar}/${r.money.dashesWithReason}` : '-').padEnd(8)}  ${first.slice(0, 100)}${more}`);
  }
  console.log('');
  if (coverage.length) {
    console.log('ROUTE COVERAGE PROBLEMS:');
    for (const c of coverage) console.log(`  - ${c}`);
    console.log('');
  }
  if (flaky.length) {
    console.log('FLAKY (failed once, passed on retry; exit code ignores these, but they can be real races):');
    for (const r of flaky) for (const n of r.notes.filter((x) => x.startsWith('attempt 1:'))) console.log(`  ${r.route}  ${n.slice(0, 200)}`);
    console.log('');
  }
  console.log(`${results.length - failed.length - flaky.length}/${results.length} routes passed, ${flaky.length} flaky, ${failed.length} failed in ${(totalMs / 1000).toFixed(0)}s. Report: ${join(outDir, 'report.json').replace(`${REPO}/`, '')}`);
  console.log('Screenshots contain real owner data: keep them under output/ (gitignored).');
  process.exit(failed.length || coverage.length ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(2);
});
