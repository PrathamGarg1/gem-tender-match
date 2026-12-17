import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { readFile, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { expect, test } from '@playwright/test';

const button = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' });
const shot = async (page, name) => {
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
    .toBeLessThanOrEqual(1);
  if (new URL(page.url()).pathname.startsWith('/admin/')) {
    const body = page.locator('body');
    await expect(body).toHaveCSS('--color-background', /\S/);
    await expect(body).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
    // WebKit screenshots inject a style blocked by the dashboard's CSP.
    // Record the accessibility tree to preserve the policy and console checks.
    if (page.context().browser().browserType().name() === 'webkit') {
      await writeFile(test.info().outputPath(name + '.aria.yml'), await body.ariaSnapshot());
      return;
    }
  }
  await page.screenshot({ path: test.info().outputPath(name + '.png'), animations: 'disabled' });
};

test.describe.configure({ mode: 'serial' });
const issues = [];
test.beforeEach(async ({ page }) => {
  issues.length = 0;
  page.on('pageerror', (err) => issues.push(err.message));
  page.on('console', (msg) => {
    if (msg.type() === 'error') issues.push(msg.text().slice(0, 180));
  });
  page.on('response', (response) => {
    if (response.status() >= 400)
      issues.push(response.status() + ' ' + new URL(response.url()).pathname);
  });
  page.on('request', (req) => {
    const url = new URL(req.url());
    if (['http:', 'https:'].includes(url.protocol) && url.hostname !== '127.0.0.1')
      issues.push('Unexpected network request to ' + url.hostname);
  });
});
test.afterEach(async () => {
  expect(issues).toEqual([]);
});

test('Admin publishes a fresh catalog, checks pagination, search and run history', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1360, height: 930 });
  await page.goto('/admin/');
  await expect(page.getByTestId('open-tenders')).toHaveText('0');
  await button(page, 'Refresh GeM and update index').click();
  await expect(page.getByTestId('open-tenders')).toHaveText('54', { timeout: 60000 });
  await expect(page.getByTestId('index-version')).toContainText('Index');
  await shot(page, 'admin-dashboard');
  await button(page, 'Full index rebuild').click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toBeHidden();
  await page.getByRole('link', { name: 'Open tenders' }).click();
  const first = page.locator('.tenders li code').first();
  await expect(first).toBeVisible();
  const bid = await first.textContent();
  await button(page, 'Next').click();
  await expect(first).not.toHaveText(bid);
  await button(page, 'Previous').click();
  await expect(first).toHaveText(bid);
  await page.getByRole('searchbox').fill('RO plant');
  await button(page, 'Search').click();
  await expect(page.getByText(/matches for/)).toBeVisible();
  await expect(page.locator('.tenders li h2').first()).toContainText(/Reverse Osmosis/i);
  await page.setViewportSize({ width: 320, height: 720 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('.tenders li h2').first()).toContainText(/Reverse Osmosis/i);
  await shot(page, 'admin-compact-search');
  await page.getByRole('link', { name: 'Run history' }).click();
  await expect(page.getByRole('heading', { name: 'Run history' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Catalog runs' })).toBeVisible();
  await shot(page, 'admin-compact-history');
});

test('Seller searches, answers before checking documents, gets five matches and verifies evidence', async ({
  page,
}) => {
  const searches = [],
    ranks = [];
  page.on('request', (req) => {
    if (req.url().endsWith('/v1/search')) searches.push(req.postDataJSON());
    if (req.url().endsWith('/rank')) ranks.push(req.postDataJSON());
  });
  await page.goto('/');
  await page.getByTestId('supply-skip').click();
  await expect(page.getByTestId('catalog-time')).toBeVisible();
  await expect(button(page, /GEM\/2026/).first()).toBeVisible();
  await shot(page, 'seller-home');
  await button(page, 'Search tenders').click();
  await expect(page.getByTestId('search-input')).toBeFocused();
  await expect(page.getByText(/Enter at least 2 characters/)).toBeVisible();
  expect(searches).toHaveLength(0);
  await button(page, 'Sort by newest').click();
  await expect(button(page, 'Sort by closing soon')).toBeVisible();
  await page.getByTestId('search-input').fill('RO plant');
  await page.getByTestId('search-submit').click();
  await expect(page.getByTestId('results-count')).toContainText('50 open tenders');
  await expect(button(page, /^Result 1\./)).toContainText('Reverse Osmosis');
  await shot(page, 'seller-search');
  expect(searches).toEqual([{ query: 'RO plant', limit: 50, start_analysis: false }]);
  await button(page, /^Result 1\./).click();
  await expect(page.getByTestId('not-read')).toBeVisible();
  await expect(page.getByTestId('check-one')).toBeInViewport();
  await shot(page, 'seller-unread');
  await page.getByTestId('check-one').click();
  await expect(page.getByText('Does this tender fit?')).toBeVisible();
  await expect(button(page, 'Check this tender')).toBeVisible();
  expect(searches).toHaveLength(1);
  await page.goBack();
  await expect(page.getByTestId('check-one')).toBeVisible();
  await page.goBack();
  await expect(button(page, 'Advanced Search')).toBeVisible();
  await page.getByTestId('find-best').click();
  await expect(page.getByText(/Amazon Bedrock|memory until reload/)).toHaveCount(0);
  await expect(button(page, 'Check PDFs & shortlist')).toBeVisible();
  await shot(page, 'seller-advanced');
  expect(ranks).toHaveLength(0);
  expect(searches.filter((s) => s.start_analysis)).toHaveLength(0);
  await page.getByTestId('capabilities-input').fill('RO plants up to 2000 LPH with installation');
  await button(page, 'Show all states and union territories').click();
  await page.getByTestId('state-search').fill('Mahar');
  await page.getByText('Maharashtra', { exact: true }).click();
  await button(page, 'Done selecting locations').click();
  await page.getByTestId('emd-input').fill('10000000001');
  await expect(page.getByTestId('prefs-submit')).toBeDisabled();
  await page.getByTestId('emd-input').fill('1,00,000');
  await shot(page, 'seller-profile');
  await page.getByTestId('prefs-submit').click();
  await expect(page.getByTestId('all-tenders')).toBeVisible();
  await expect(button(page, /^Open Reverse Osmosis/i).first()).toBeAttached();
  await shot(page, 'seller-progress');
  await expect(page.getByTestId('complete-note')).toBeAttached({ timeout: 75000 });
  await expect(page.getByText('5 shortlisted from 50 tenders')).toBeVisible();
  await expect(button(page, 'Open tender detail')).toHaveCount(5);
  expect(searches.filter((s) => s.start_analysis)).toHaveLength(1);
  expect(ranks).toHaveLength(1);
  expect(ranks[0]).toMatchObject({
    search_intent: 'RO plant',
    max_emd_inr: 100000,
    service_states: ['Maharashtra'],
  });
  await shot(page, 'seller-matches');
  await button(page, 'Open tender detail').first().click();
  await expect(page.getByTestId('detail-scroll')).toBeVisible();
  await expect(page.getByText('Rejection risk').first()).toBeAttached();
  await expect(button(page, 'Open original tender PDF')).toBeVisible();
  await shot(page, 'seller-detail');
  await button(page, /^Show source/)
    .first()
    .click();
  await expect(button(page, 'Hide source lines')).toBeVisible();
  await expect(button(page, 'Open original file').first()).toBeVisible();
  await shot(page, 'seller-source');
  await button(page, 'Jump to Eligibility').click();
  await expect(page.getByText('Eligibility and terms', { exact: true })).toBeInViewport();
  await shot(page, 'seller-eligibility');
  await button(page, 'Jump to Key points').click();
  await expect(page.getByText('Important points', { exact: true })).toBeInViewport();
  await expect(page.getByText(/The buyer may inspect the goods before dispatch/)).toBeInViewport();
  await shot(page, 'seller-points');
  await button(page, 'Jump to Items').click();
  await expect(
    page.getByText(/^(Items and quantities|Bill of quantities)$/).first(),
  ).toBeInViewport();
  await shot(page, 'seller-items');
  await page.goBack();
  await expect(page.getByTestId('all-tenders')).toHaveText('All 50 tenders');
  await expect(button(page, /^View all .*tenders/)).toHaveCount(0);
  await page.goBack();
  await page.goBack();
  await expect(page.getByTestId('resume-banner')).toBeVisible();
  await page.getByTestId('resume-banner').click();
  await expect(page.getByTestId('complete-note')).toBeAttached();
  expect(ranks).toHaveLength(1);
  await page.goBack();
  await button(page, 'Settings and privacy').click();
  await page.getByTestId('delete-data').click();
  await button(page, 'Confirm deletion').click();
  await expect(page.getByTestId('deleted')).toBeVisible();
  await button(page, 'Back to search').click();
  await expect(page.getByTestId('search-input')).toBeVisible();
  await expect(page.getByTestId('resume-banner')).toHaveCount(0);
  await expect(button(page, /Search again/)).toHaveCount(0);
});

test('Seller adds an unlisted product and reviews exemptions before any PDF job', async ({
  page,
}) => {
  const requests = [];
  page.on('request', (r) => {
    if (r.url().endsWith('/v1/search')) requests.push(r.postDataJSON());
  });
  await page.goto('/');
  const tap = async (id) => page.getByTestId(id).click();
  await expect(button(page, 'Choose my products')).toBeVisible();
  await shot(page, 'welcome');
  await tap('choose-products');
  await expect(page.getByText('What do you supply?', { exact: true })).toBeVisible();
  await button(page, 'Solar lights').click();
  await button(page, 'RO plants').click();
  await shot(page, 'supply-picks');
  await page.getByTestId('supply-name').fill('3D printing');
  await expect(page.getByText('3D Printing Service', { exact: true })).toBeVisible();
  const query = 'Drip irrigation tubing 16 mm';
  await page.getByTestId('supply-name').fill(query);
  await shot(page, 'supply-custom');
  await tap('custom-add');
  await tap('supply-next');
  await button(page, 'Gujarat').click();
  await page.getByTestId('supply-location').fill('raja');
  await button(page, 'Rajasthan').click();
  await shot(page, 'supply-states');
  await tap('supply-next');
  await tap('supply-2-0');
  await shot(page, 'supply-mse');
  await tap('supply-next');
  await tap('supply-3-2');
  await shot(page, 'supply-startup');
  await tap('supply-next');
  await expect(page.getByTestId('edit-supplies')).toBeVisible();
  expect(requests).toEqual([]);
  await shot(page, 'supply-home');
  await button(page, query).click();
  await expect(page.getByTestId('results-count')).toBeVisible();
  expect(requests).toEqual([{ query, limit: 50, start_analysis: false }]);
  await tap('find-best');
  await expect(page.getByTestId('mse-Yes')).toHaveAttribute('aria-checked', 'true');
  await expect(page.getByTestId('startup-Not sure')).toHaveAttribute('aria-checked', 'true');
  await expect(page.getByText('Gujarat', { exact: true })).toBeAttached();
  await expect(page.getByText('Rajasthan', { exact: true })).toBeAttached();
  await shot(page, 'supply-before');
  expect(requests.length).toBe(1);
});

test('Tour category cards open search and bookmarks survive navigation', async ({ page }) => {
  await page.goto('/');
  await button(page, 'Skip to search').click();
  await button(page, 'Office tech').click();
  await button(page, 'Search Desktops').click();
  const results = page.getByTestId('results-list');
  await expect(page.getByTestId('results-count')).toBeVisible();
  const save = button(results, /^Save GEM\//).first();
  const name = await save.getAttribute('aria-label');
  await save.click();
  await expect(button(results, 'Unsave ' + name.slice(5))).toBeVisible();
  await page.goBack();
  await page.getByRole('tab', { name: 'Saved' }).click();
  await expect(page.getByText(name.slice(5), { exact: true })).toBeVisible();
  await button(page, 'Unsave ' + name.slice(5)).click();
  await expect(page.getByText(/Tap the bookmark/)).toBeVisible();
  await page.getByRole('tab', { name: 'Activity' }).click();
  await expect(button(page, 'Desktops')).toBeVisible();
  await page.getByRole('tab', { name: 'Search' }).click();
  await expect(page.getByTestId('search-input')).toBeVisible();
});

test('Settings offer the existing Android package only when its app link and file exist', async ({
  page,
}) => {
  const download = button(page, 'Download Android APK');
  let configured = false;
  let fileReady = false;
  const requests = [];
  const filename = 'onbusiness-tenders.apk';
  const apkHeaders = {
    'Content-Type': 'application/vnd.android.package-archive',
    'Content-Disposition': `attachment; filename="${filename}"`,
    'Content-Length': '4',
  };
  await page.route('**/.well-known/assetlinks.json', (route) =>
    route.fulfill({
      json: configured
        ? [
            {
              relation: ['delegate_permission/common.handle_all_urls'],
              target: {
                namespace: 'android_app',
                package_name: 'in.onbusiness.gemtendermatch',
                sha256_cert_fingerprints: [Array(32).fill('FF').join(':')],
              },
            },
          ]
        : [],
    }),
  );
  const pattern = '**/downloads/' + filename;
  await page.route(pattern, (route) => {
    requests.push(route.request().method());
    return route.fulfill({
      headers: fileReady ? apkHeaders : { ...apkHeaders, 'Content-Type': 'text/html' },
      body: '',
    });
  });
  // Wait for the association/file check and icon fonts to settle before reloading.
  // A hidden button alone can also mean the check hasn't started yet.
  const loadSettings = async (navigate, responsePattern) => {
    const [response] = await Promise.all([page.waitForResponse(responsePattern), navigate()]);
    expect(await response.finished()).toBeNull();
    await expect(page.getByText('Your data', { exact: true })).toBeVisible();
    await page.evaluate(async () => {
      await document.fonts.ready;
    });
  };
  await loadSettings(() => page.goto('/settings'), '**/.well-known/assetlinks.json');
  await expect(download).toHaveCount(0);
  expect(requests).toEqual([]);
  configured = true;
  await loadSettings(() => page.reload(), pattern);
  expect(requests).toEqual(['HEAD']);
  await expect(download).toHaveCount(0);
  fileReady = true;
  await loadSettings(() => page.reload(), pattern);
  await expect(download).toBeVisible();
  // WebKit only emits a download event for an actual HTTP response.
  const server = createServer((req, res) => {
    requests.push(req.method);
    res.writeHead(200, apkHeaders);
    res.end('test');
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    const url = `http://127.0.0.1:${server.address().port}/downloads/${filename}`;
    await page.route(pattern, (route) => route.continue({ url }), { times: 1 });
    const [apk] = await Promise.all([
      page.waitForEvent('download', { timeout: 15000 }),
      download.click(),
    ]);
    expect(apk.suggestedFilename()).toBe(filename);
    expect(await apk.failure()).toBeNull();
    expect(await readFile(await apk.path(), 'utf8')).toBe('test');
    expect(requests).toEqual(['HEAD', 'HEAD', 'GET']);
    await apk.delete();
  } finally {
    server.close();
  }
});

for (const [width, height, mode] of [
  [320, 690, 'light'],
  [375, 812, 'dark'],
  [844, 390, 'light'],
  [768, 1024, 'dark'],
  [1440, 900, 'light'],
]) {
  test('Browse-only layout ' + width + ' ' + mode, async ({ page, context }) => {
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ colorScheme: mode });
    await page.goto('/');
    await page.getByTestId('supply-skip').click();
    await expect(button(page, /GEM\/2026/).first()).toBeVisible();
    // Start the offline transition from a fully rendered catalog. The first
    // tender can appear before the new product illustrations finish loading.
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => Promise.all(Array.from(document.images, (image) => image.decode())));
    await shot(page, 'home-' + width);
    await context.setOffline(true);
    await expect(page.getByTestId('offline-banner')).toBeVisible();
    await context.setOffline(false);
    await expect(page.getByTestId('offline-banner')).toHaveCount(0);
    await page.getByTestId('search-input').fill('Solar lights');
    await page.getByTestId('search-submit').click();
    await expect(page.getByTestId('results-count')).toBeVisible();
    await expect(page.getByTestId('find-best')).toBeInViewport();
    await shot(page, 'results-' + width);
  });
}

test('A deadline passes offline and reconnecting refills the same catalog safely', async ({
  page,
  context,
}) => {
  await page.clock.install();
  const searches = [];
  await page.route('**/v1/search', async (route) => {
    searches.push(route.request().postDataJSON());
    const response = await route.fetch();
    const json = await response.json();
    if (searches.length === 1) {
      json.candidates = [
        { ...json.candidates[0], end_at: new Date(Date.now() + 30000).toISOString() },
      ];
    }
    await route.fulfill({ response, json });
  });
  await page.goto('/results?q=RO%20plant');
  await expect(page.getByTestId('results-count')).toContainText('1 open tender');
  await context.setOffline(true);
  await expect(page.getByTestId('offline-banner')).toBeVisible();
  await expect(page.getByTestId('find-best')).toBeDisabled();
  await page.clock.fastForward(35000);
  await expect(page.getByTestId('find-best')).toHaveCount(0);
  expect(searches).toHaveLength(1);
  await context.setOffline(false);
  await expect(page.getByTestId('results-count')).toContainText('50 open tenders');
  await expect(page.getByTestId('find-best')).toBeEnabled();
  expect(searches).toEqual(Array(2).fill({ query: 'RO plant', limit: 50, start_analysis: false }));
});

test('Publishing in admin refreshes an open seller search without starting document jobs', async ({
  page,
  context,
}) => {
  const searches = [];
  page.on('request', (request) => {
    if (request.url().endsWith('/v1/search')) searches.push(request.postDataJSON());
    if (request.url().includes('/v1/analysis-jobs/')) issues.push('Unexpected analysis request');
  });
  await page.clock.install();
  const search = () => page.waitForResponse((r) => r.url().endsWith('/v1/search') && r.ok());
  const first = search();
  await page.goto('/results?q=RO%20plant');
  const original = await (await first).json();
  await expect(page.getByTestId('results-count')).toBeVisible();
  const admin = await context.newPage();
  await admin.goto('/admin/');
  await expect(admin.getByText('v' + original.catalog_version, { exact: true })).toBeVisible();
  await button(admin, 'Refresh GeM and update index').click();
  const published = admin.getByText('v' + (original.catalog_version + 1), { exact: true });
  const failed = admin.getByTestId('run-state').filter({ hasText: /Failed|Interrupted/ });
  await expect(published.or(failed)).toBeVisible({ timeout: 60000 });
  await expect(admin.getByTestId('run-state')).toHaveText(/Succeeded/);
  await expect(published).toBeVisible();
  const next = search();
  await admin.close();
  await page.bringToFront();
  await page.clock.fastForward(61000);
  const updated = await (await next).json();
  expect(updated.catalog_version).toBe(original.catalog_version + 1);
  expect(updated.analysis_job).toBeNull();
  await expect(page.getByTestId('find-best')).toBeEnabled();
  // An unchanged catalog requires only the lightweight feed version check.
  const probe = page.waitForResponse((r) => r.url().includes('/v1/tenders?limit=1'));
  await page.clock.fastForward(61000);
  await probe;
  expect(searches).toEqual(Array(2).fill({ query: 'RO plant', limit: 50, start_analysis: false }));
});

test('Admin checks PKCE, bearer-only access and sign-out using an isolated hosted-login fixture', async ({
  page,
  baseURL,
  browserName,
}) => {
  const origin = 'https://127.0.0.1:9443';
  const domain = new URL(origin).host;
  const secrets = [];
  const tokens = [];
  let challenge;
  // Apply the same connect-src allowance as a deployed server, only for the in-process fixture.
  await page.route(/\/admin\/(?:callback(?:\?.*)?)?$/, async (route) => {
    const response = await route.fetch();
    const headers = response.headers();
    headers['content-security-policy'] = headers['content-security-policy'].replace(
      "connect-src 'self'",
      "connect-src 'self' " + origin,
    );
    await route.fulfill({ response, headers });
  });
  await page.route('**/admin/config.json', (route) =>
    route.fulfill({
      json: { authRequired: true, cognitoDomain: domain, clientId: 'fixture-client' },
    }),
  );
  await page.route(origin + '/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const params = url.searchParams;
    const body = new URLSearchParams(request.postData() ?? '');
    const headers = { 'Access-Control-Allow-Origin': baseURL };
    if (url.pathname === '/oauth2/authorize') {
      expect(params.get('response_type')).toBe('code');
      expect(params.get('client_id')).toBe('fixture-client');
      expect(params.get('redirect_uri')).toBe(baseURL + '/admin/callback');
      expect(params.get('code_challenge_method')).toBe('S256');
      expect(params.get('state')).toBeTruthy();
      challenge = params.get('code_challenge');
      const callback = new URL(params.get('redirect_uri'));
      callback.searchParams.set('code', 'fixture-code');
      callback.searchParams.set('state', params.get('state'));
      return route.fulfill({
        contentType: 'text/html',
        body: '<a href="' + callback.href + '">Continue as fixture admin</a>',
      });
    }
    if (url.pathname === '/oauth2/token') {
      expect(body.get('code')).toBe('fixture-code');
      expect(body.get('client_id')).toBe('fixture-client');
      expect(createHash('sha256').update(body.get('code_verifier')).digest('base64url')).toBe(
        challenge,
      );
      tokens.push('exchange');
      return route.fulfill({
        headers,
        json: { access_token: 'local-access', refresh_token: 'local-refresh', expires_in: 3600 },
      });
    }
    if (url.pathname === '/oauth2/revoke') {
      expect(body.get('token')).toBe('local-refresh');
      tokens.push('revoke');
      return route.fulfill({ headers, body: '' });
    }
    expect(url.pathname).toBe('/logout');
    expect(params.get('logout_uri')).toBe(baseURL + '/admin/');
    // Playwright WebKit rejects synthetic 3xx responses. The test identity
    // provider can navigate back through a document in the same tab.
    if (browserName === 'webkit') {
      return route.fulfill({
        contentType: 'text/html',
        body: `<meta http-equiv="refresh" content="0;url=${baseURL}/admin/">`,
      });
    }
    return route.fulfill({ status: 302, headers: { location: params.get('logout_uri') } });
  });
  page.on('request', (req) => {
    if (new URL(req.url()).pathname.startsWith('/v1/admin/'))
      secrets.push(req.headers().authorization);
  });
  await page.goto('/admin/');
  await expect(button(page, 'Sign in')).toBeVisible();
  await expect(button(page, 'Refresh GeM and update index')).toHaveCount(0);
  expect(secrets).toEqual([]);
  await shot(page, 'admin-sign-in');
  await button(page, 'Sign in').click();
  await page.getByRole('link', { name: 'Continue as fixture admin' }).click();
  await expect(button(page, 'Sign out')).toBeVisible();
  await expect(page.getByTestId('open-tenders')).toHaveText(/^\d+$/);
  expect(page.url()).toBe(baseURL + '/admin/');
  expect(secrets.length).toBeGreaterThanOrEqual(2);
  expect(secrets.every((value) => value === 'Bearer local-access')).toBe(true);
  await button(page, 'Sign out').click();
  await expect(button(page, 'Sign in')).toBeVisible();
  expect(page.url()).toBe(baseURL + '/admin/');
  expect(tokens).toEqual(['exchange', 'revoke']);
  expect(await page.evaluate(() => sessionStorage.getItem('onbusiness.admin.tokens'))).toBeNull();
});
