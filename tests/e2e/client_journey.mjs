// Mobile-style journey through the built @onbusiness/api-client against a running API.
// Run by tests/e2e/test_local_stack.py; prints one JSON summary line and exits non-zero on failure.
//
//   BASE_URL=http://127.0.0.1:8000 ADMIN_TOKEN=... node tests/e2e/client_journey.mjs
import { randomUUID } from 'node:crypto';
import { createApi, ApiClientError } from '../../packages/api-client/dist/index.js';

const baseUrl = process.env.BASE_URL;
const adminToken = process.env.ADMIN_TOKEN;
// A different device behind the load balancer, so it gets its own active-analysis slot.
const deviceFetch = (input, init) => {
  const request = new Request(input, init);
  request.headers.set('X-Forwarded-For', process.env.CLIENT_IP ?? '198.51.100.24');
  return fetch(request);
};
const api = createApi({ baseUrl, timeoutMs: 10000, fetch: deviceFetch });
const admin = createApi({ baseUrl, getAccessToken: () => adminToken });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function check(condition, message) {
  if (!condition) throw new Error(message);
}

const summary = {};
summary.live = (await api.live()).status;
summary.adminGroups = (await admin.adminMe()).groups;

const search = await api.search({ query: 'cctv camera surveillance', limit: 5 });
check(search.candidates.length > 0, 'search returned nothing');
check(
  /CCTV/.test(search.candidates[0].title),
  `unexpected top result ${search.candidates[0].title}`,
);
summary.topResult = search.candidates[0].title;

const started = await api.search(
  { query: 'cctv camera surveillance', limit: 10, start_analysis: true },
  randomUUID(),
);
const job = started.analysis_job;
check(job && job.job_token.length >= 43, 'analysis did not start');

let state;
for (let i = 0; i < 200; i += 1) {
  state = await api.job(job.job_id, job.job_token);
  if (state.status !== 'processing') break;
  await sleep(100);
}
check(state.status === 'batch_ready', `job stuck in ${state.status}`);
summary.processed = state.processed_count;

const best = await api.rank(job.job_id, job.job_token, {
  service_states: ['Maharashtra', 'Uttar Pradesh'],
  capabilities: 'CCTV installation',
});
check(best.recommendations.length === 5, 'expected five ranked tenders');
check(
  best.recommendations.every((r) => /CCTV/.test(r.title) && r.why.length > 0),
  'recommendations must explain the matched CCTV tenders',
);
summary.rankStatus = best.status;
summary.recommendations = best.recommendations.length;

try {
  await api.job(job.job_id, 'x'.repeat(43));
  throw new Error('wrong token accepted');
} catch (error) {
  check(
    error instanceof ApiClientError && error.status === 404,
    'wrong token not rejected with 404',
  );
  summary.wrongToken = error.status;
}

console.log(JSON.stringify(summary));
