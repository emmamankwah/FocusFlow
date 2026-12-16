/**
 * FocusFlow end-to-end browser + multi-device responsive verification suite.
 *
 * Expects:
 *   - Vite frontend running at E2E_BASE_URL (default http://127.0.0.1:3000)
 *   - FastAPI backend reachable via Vite proxy (default http://127.0.0.1:8000)
 *   - E2E_ADMIN_EMAIL / E2E_ADMIN_PASSWORD (admin test account)
 *   - E2E_USER_EMAIL / E2E_USER_PASSWORD (standard user test account)
 */

import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { chromium } from 'playwright'

const BASE_URL = (process.env.E2E_BASE_URL || 'http://127.0.0.1:3000').replace(/\/+$/, '')
const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD
const USER_EMAIL = process.env.E2E_USER_EMAIL
const USER_PASSWORD = process.env.E2E_USER_PASSWORD
const SCREENSHOT_DIR = process.env.E2E_SCREENSHOT_DIR || ''

if (!ADMIN_EMAIL || !ADMIN_PASSWORD || !USER_EMAIL || !USER_PASSWORD) {
  console.error('Missing E2E_ADMIN_EMAIL/PASSWORD or E2E_USER_EMAIL/PASSWORD env vars.')
  process.exit(1)
}

if (SCREENSHOT_DIR) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true })
}

const VIEWPORTS = [
  { name: 'mobile', width: 390, height: 844 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'desktop', width: 1280, height: 800 },
]

async function assertNoHorizontalOverflow(page, label) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }))
  assert.ok(
    metrics.scrollWidth <= metrics.clientWidth + 2,
    `Horizontal overflow on ${label}: scrollWidth=${metrics.scrollWidth} > clientWidth=${metrics.clientWidth}`,
  )
}

async function maybeShot(page, filename) {
  if (!SCREENSHOT_DIR) return
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, filename), fullPage: false })
}

async function loginViaUi(page, email, password) {
  await page.goto(`${BASE_URL}/login`, { waitUntil: 'networkidle' })
  await page.fill('#email', email)
  await page.fill('#password', password)
  await Promise.all([
    page.waitForURL((url) => url.pathname === '/dashboard', { timeout: 15_000 }),
    page.click('button[type="submit"]'),
  ])
  await page.waitForSelector('#sec-overview', { timeout: 15_000 })
}

async function launchBrowser() {
  for (const opts of [
    { headless: true },
    { channel: 'chrome', headless: true },
    { channel: 'msedge', headless: true },
  ]) {
    try {
      return await chromium.launch(opts)
    } catch {
      // Try next installed Chromium channel.
    }
  }
  throw new Error('No Chromium/Edge/Chrome browser available for Playwright.')
}

async function run() {
  const browser = await launchBrowser()
  const pageErrors = []

  try {
    // 1. Public pages responsive check across mobile, tablet, desktop
    const guestCtx = await browser.newContext({ viewport: VIEWPORTS[2] })
    const guestPage = await guestCtx.newPage()
    guestPage.on('pageerror', (err) => pageErrors.push(`guest: ${err.message}`))

    for (const vp of VIEWPORTS) {
      await guestPage.setViewportSize({ width: vp.width, height: vp.height })
      for (const route of ['/', '/login', '/signup', '/does-not-exist-404']) {
        await guestPage.goto(`${BASE_URL}${route}`, { waitUntil: 'networkidle' })
        await assertNoHorizontalOverflow(guestPage, `${route}@${vp.name}`)
      }
      if (vp.name === 'mobile' || vp.name === 'desktop') {
        await guestPage.goto(`${BASE_URL}/`, { waitUntil: 'networkidle' })
        await maybeShot(guestPage, `landing-${vp.name}.png`)
      }
    }

    // Unauthenticated access to protected routes redirects to /login
    await guestPage.goto(`${BASE_URL}/dashboard`, { waitUntil: 'networkidle' })
    assert.equal(new URL(guestPage.url()).pathname, '/login')
    await guestPage.goto(`${BASE_URL}/admin`, { waitUntil: 'networkidle' })
    assert.equal(new URL(guestPage.url()).pathname, '/login')
    await guestCtx.close()
    console.log('[E2E] Public pages & guest route guards passed (mobile/tablet/desktop)')

    // 2. Standard user RBAC check: cannot access /admin
    const userCtx = await browser.newContext({ viewport: VIEWPORTS[2] })
    const userPage = await userCtx.newPage()
    userPage.on('pageerror', (err) => pageErrors.push(`user: ${err.message}`))
    await loginViaUi(userPage, USER_EMAIL, USER_PASSWORD)
    await userPage.goto(`${BASE_URL}/admin`, { waitUntil: 'networkidle' })
    assert.equal(
      new URL(userPage.url()).pathname,
      '/dashboard',
      'Standard user must be redirected away from /admin',
    )
    await userCtx.close()
    console.log('[E2E] Standard user RBAC guard on /admin passed')

    // 3. Admin user full E2E flow: login, in-memory token check, reload refresh,
    //    Dashboard mutations, AI Planner chat/RAG, Admin Analytics, responsive audit, logout
    const adminCtx = await browser.newContext({ viewport: VIEWPORTS[2] })
    const page = await adminCtx.newPage()
    page.on('pageerror', (err) => pageErrors.push(`admin: ${err.message}`))

    await loginViaUi(page, ADMIN_EMAIL, ADMIN_PASSWORD)

    // Verify access token is NOT in localStorage or sessionStorage
    const storedTokens = await page.evaluate(() => ({
      lsToken: localStorage.getItem('token'),
      ssToken: sessionStorage.getItem('token'),
      cookies: document.cookie,
    }))
    assert.equal(storedTokens.lsToken, null, 'Access token must never be stored in localStorage')
    assert.equal(storedTokens.ssToken, null, 'Access token must never be stored in sessionStorage')
    assert.ok(storedTokens.cookies.includes('focusflow_csrf='), 'CSRF cookie must be present')

    // Full page reload must restore session transparently via HttpOnly refresh cookie
    await page.reload({ waitUntil: 'networkidle' })
    await page.waitForSelector('#sec-overview', { timeout: 15_000 })
    assert.equal(new URL(page.url()).pathname, '/dashboard')
    console.log('[E2E] In-memory token + HttpOnly refresh cookie reload persistence passed')

    // Work Inbox: create task & verify no duplicate course prefix
    await page.click('button:has-text("Post work")')
    await page.fill('#ffd-work-form input[placeholder*="Lab report"]', 'Midterm study sheet')
    await page.fill('#ffd-work-form input[placeholder*="CHEM 230"]', 'MATH 210')
    const tomorrow = new Date(Date.now() + 2 * 86400000).toISOString().slice(0, 10)
    await page.fill('#ffd-work-form input[type="date"]', tomorrow)
    await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/ai/planner/tasks') && res.request().method() === 'POST' && res.status() === 201,
      ),
      page.click('#ffd-work-form button[type="submit"]'),
    ])
    await page.waitForSelector('text=Midterm study sheet', { timeout: 10_000 })
    const bodyText = await page.textContent('#sec-work')
    assert.ok(!bodyText.includes('MATH 210: Midterm study sheet'), 'Course prefix must not duplicate in title')

    // Re-plan my week triggers real POST /ai/planner/generate
    const [genResp] = await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/ai/planner/generate') && res.request().method() === 'POST',
        { timeout: 15_000 },
      ),
      page.click('.ff-top button:has-text("Re-plan my week")'),
    ])
    assert.equal(
      genResp.status(),
      200,
      `Expected 200 from POST /ai/planner/generate, got ${genResp.status()}: ${await genResp.text()}`,
    )

    // Add manual block in Today's Plan (pick a slot outside default 18:00-22:00 auto window)
    const addLog = []
    const onReq = (r) => addLog.push(`REQ ${r.method()} ${new URL(r.url()).pathname}`)
    const onRes = (r) => addLog.push(`RES ${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`)
    const onCon = (m) => addLog.push(`CONSOLE ${m.type()}: ${m.text()}`)
    page.on('request', onReq)
    page.on('response', onRes)
    page.on('console', onCon)
    await page.click('.ff-top button:has-text("Add block")')
    await page.waitForSelector('#ffd-task-title', { state: 'visible', timeout: 5_000 })
    await page.fill('#ffd-task-title', 'Deep review session')
    await page.fill('#ffd-task-time', '22:15')
    let blockResp
    try {
      ;[blockResp] = await Promise.all([
        page.waitForResponse(
          (res) => res.url().includes('/ai/planner/schedule/blocks') && res.request().method() === 'POST',
          { timeout: 10_000 },
        ),
        page.click('#ff-addform button[type="submit"]'),
      ])
    } catch (err) {
      const formErr = await page.textContent('#ff-addform [role="alert"]').catch(() => '')
      const titleV = await page.inputValue('#ffd-task-title').catch(() => '')
      const timeV = await page.inputValue('#ffd-task-time').catch(() => '')
      throw new Error(`Add block timeout: title=${titleV} time=${timeV} formErr=${formErr} log=${JSON.stringify(addLog)}`)
    } finally {
      page.off('request', onReq)
      page.off('response', onRes)
      page.off('console', onCon)
    }
    assert.equal(
      blockResp.status(),
      201,
      `Expected 201 from POST /ai/planner/schedule/blocks, got ${blockResp.status()}: ${await blockResp.text()}`,
    )
    await page.waitForSelector('text=Deep review session', { timeout: 10_000 })

    // Save planner settings
    await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/ai/planner/settings') && res.request().method() === 'PUT' && res.status() === 200,
      ),
      page.click('button:has-text("Save planner settings")'),
    ])

    // Add a fixed commitment
    await page.fill('input[aria-label="Commitment title"]', 'Physics Lab')
    await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/ai/planner/events') && res.request().method() === 'POST' && res.status() === 201,
      ),
      page.click('button:has-text("Add commitment")'),
    ])
    await page.waitForSelector('text=Physics Lab', { timeout: 10_000 })
    console.log('[E2E] Dashboard Work Inbox, Re-plan, Manual Block, Settings & Commitments passed')

    // Responsive check on /dashboard across mobile, tablet, desktop
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height })
      await assertNoHorizontalOverflow(page, `/dashboard@${vp.name}`)
      if (vp.name === 'mobile' || vp.name === 'desktop') {
        await maybeShot(page, `dashboard-${vp.name}.png`)
      }
    }

    // Navigate to /ai-planner, check chat payload omits client context, test Documents paste + delete
    await page.setViewportSize({ width: 1280, height: 800 })
    let sawChatRequest = false
    let chatPayloadHasContext = false
    page.on('request', (req) => {
      if (req.url().endsWith('/ai/chat') && req.method() === 'POST') {
        sawChatRequest = true
        try {
          const parsed = JSON.parse(req.postData() || '{}')
          if ('context' in parsed) chatPayloadHasContext = true
        } catch {
          // ignore
        }
      }
    })
    await page.goto(`${BASE_URL}/ai-planner`, { waitUntil: 'networkidle' })
    await page.fill('#ffd-chat-input-full', 'What should I focus on next?')
    await Promise.all([
      page.waitForResponse((res) => res.url().endsWith('/ai/chat'), { timeout: 30_000 }).catch(() => null),
      page.click('button[aria-label="Send message"]'),
    ])
    assert.ok(sawChatRequest, 'Expected /ai/chat request to be sent')
    assert.equal(chatPayloadHasContext, false, 'Frontend must NOT send client-supplied context to /ai/chat')

    // Paste note in Documents panel and delete it
    await page.click('button:has-text("Paste note")')
    await page.fill('input[placeholder*="Week 6 Lecture Notes"]', 'E2E Study Note')
    await page.fill('textarea[placeholder*="Paste syllabus text"]', 'FocusFlow schedules tasks deterministically before deadlines.')
    await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/ai/documents/text') && res.status() === 200,
        { timeout: 90_000 },
      ),
      page.click('button:has-text("Save & index")'),
    ])
    await page.waitForSelector('text=E2E Study Note', { timeout: 10_000 })
    await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/ai/documents/') && res.request().method() === 'DELETE' && res.status() === 200,
      ),
      page.click('button[aria-label="Delete E2E Study Note"]'),
    ])

    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height })
      await assertNoHorizontalOverflow(page, `/ai-planner@${vp.name}`)
      if (vp.name === 'mobile' || vp.name === 'desktop') {
        await maybeShot(page, `ai-planner-${vp.name}.png`)
      }
    }
    console.log('[E2E] AI Planner chat contract, Documents note CRUD & responsive checks passed')

    // 4. Admin Analytics Dashboard check across mobile, tablet, desktop
    await page.setViewportSize({ width: 1280, height: 800 })
    const [analyticsResp] = await Promise.all([
      page.waitForResponse((res) => res.url().includes('/api/admin/analytics') && res.status() === 200),
      page.goto(`${BASE_URL}/admin`, { waitUntil: 'networkidle' }),
    ])
    const analyticsJson = await analyticsResp.json()
    assert.ok(analyticsJson.overview.totalUsers >= 2)
    assert.equal(analyticsJson.systemHealth.postgres, 'ok')
    assert.equal(analyticsJson.systemHealth.redis, 'ok')
    await page.waitForSelector('h1:has-text("Admin Analytics")', { timeout: 10_000 })
    await page.waitForSelector('#sec-admin-users', { timeout: 10_000 })

    // Switch time window to 30d
    await Promise.all([
      page.waitForResponse((res) => res.url().includes('/api/admin/analytics?days=30') && res.status() === 200),
      page.click('button:has-text("30d")'),
    ])

    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height })
      await assertNoHorizontalOverflow(page, `/admin@${vp.name}`)
      if (vp.name === 'mobile' || vp.name === 'tablet' || vp.name === 'desktop') {
        await maybeShot(page, `admin-${vp.name}.png`)
      }
    }
    console.log('[E2E] Admin Analytics live KPIs, charts, health & responsive checks passed')

    // 5. Logout revokes session and reload stays on /login
    await page.setViewportSize({ width: 1280, height: 800 })
    await Promise.all([
      page.waitForURL((url) => url.pathname === '/login', { timeout: 15_000 }),
      page.click('button:has-text("Log out")'),
    ])
    await page.goto(`${BASE_URL}/dashboard`, { waitUntil: 'networkidle' })
    assert.equal(new URL(page.url()).pathname, '/login', 'Reload after logout must stay unauthenticated')
    console.log('[E2E] Logout + session revocation passed')

    await adminCtx.close()
  } finally {
    await browser.close()
  }

  assert.deepEqual(pageErrors, [], `Uncaught browser page errors: ${pageErrors.join('; ')}`)
  console.log('[E2E] ALL PLAYWRIGHT E2E & RESPONSIVE CHECKS PASSED (0 errors)')
}

run().catch((err) => {
  console.error('[E2E] FAILED:', err)
  process.exit(1)
})
