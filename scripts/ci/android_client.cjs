// Only the Android client identifiers are used by Gradle. Never pass a server key to CI.
const fs = require('node:fs');
const path = require('node:path');
const verify = process.argv[2] === 'verify';
const pkg = process.env.ANDROID_APPLICATION_ID || 'in.onbusiness.gemtendermatch';
const dir = process.env.RUNNER_TEMP;
const file = path.join(dir, 'google-services.json');
if (file !== process.env.GOOGLE_SERVICES_JSON) throw Error('Invalid Android settings path');
const input = verify
  ? fs.readFileSync(file, 'utf8')
  : Buffer.from(process.env.FIREBASE_ANDROID_CLIENT_B64 || '', 'base64').toString('utf8');
function fail() {
  throw Error('Android client settings missing or invalid for ' + pkg);
}
if (!input || /private_key|client_secret|service_account|BEGIN.*KEY|client_email/i.test(input))
  fail();
let config;
try {
  config = JSON.parse(input);
} catch {
  fail();
}
const project = config?.project_info;
const clients = config?.client?.filter?.(
  (c) => c.client_info?.android_client_info?.package_name === pkg,
);
const id = clients?.[0]?.client_info?.mobilesdk_app_id;
const key = clients?.[0]?.api_key?.[0]?.current_key;
if (
  project?.project_id !== 'onbusiness-tenders' ||
  !/^\d+$/.test(project.project_number) ||
  clients?.length !== 1 ||
  !/^1:\d+:android:[a-f\d]+$/i.test(id) ||
  id.split(':')[1] !== project.project_number ||
  !/^AIza[\w-]{35}$/.test(key)
)
  fail();
if (!verify) {
  const output = {
    project_info: { project_id: project.project_id, project_number: project.project_number },
    client: [
      {
        client_info: { mobilesdk_app_id: id, android_client_info: { package_name: pkg } },
        api_key: [{ current_key: key }],
      },
    ],
    configuration_version: '1',
  };
  fs.writeFileSync(file, JSON.stringify(output), { mode: 0o600, flag: 'wx' });
} else {
  const resources = fs.readFileSync(path.join(dir, 'ob-resources.txt'), 'utf8');
  const manifest = fs.readFileSync(path.join(dir, 'ob-manifest.txt'), 'utf8');
  if (
    ![id, key, project.project_number, project.project_id].every((value) =>
      resources.includes(value),
    )
  )
    throw Error('APK does not contain the expected Android client resources');
  for (const value of [
    'com.google.firebase.MESSAGING_EVENT',
    'firebase_messaging_auto_init_enabled',
    'firebase_analytics_collection_enabled',
    'analysis-ready',
  ]) {
    if (!manifest.includes(value))
      throw Error('APK missing required notification setting: ' + value);
  }
}
console.log((verify ? 'Verified APK for ' : 'Prepared Android client for ') + pkg);
