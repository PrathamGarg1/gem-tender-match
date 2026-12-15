// CI-only fallback for a Plugin Portal outage. React Native's included Gradle
// build targets JDK 17 and already disables its own ktfmtCheck tasks. Neither
// the optional JDK downloader nor ktfmt is needed to compile the application.
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const assert = require('node:assert/strict');

assert.equal(process.env.GITHUB_ACTIONS, 'true');
assert.equal(process.env.RUNNER_OS, 'Linux');
assert.equal(process.env.API_PUBLIC_URL, 'https://api.example.invalid');
const rn = createRequire(require.resolve('react-native/package.json', { paths: ['apps/mobile'] }));
const root = path.dirname(rn.resolve('@react-native/gradle-plugin/package.json'));
assert.equal(rn('@react-native/gradle-plugin/package.json').version, '0.88.2');

function replace(file, before, after) {
  const target = path.join(root, file);
  const source = fs.readFileSync(target, 'utf8');
  const updated = source.replace(before, after);
  assert.notEqual(source, updated, 'Review React Native build file ' + file);
  // Never write through a pnpm hard link to the shared package store.
  fs.writeFileSync(target + '.ci', updated, { flag: 'wx' });
  fs.renameSync(target + '.ci', target);
}

if (process.argv[2] === 'local-jdk') {
  console.log('Using the runner JDK 17 for the React Native Gradle build.');
  replace(
    'settings.gradle.kts',
    'plugins { id("org.gradle.toolchains.foojay-resolver-convention").version("1.0.0") }',
    '',
  );
} else if (process.argv[2] === 'unused-formatter') {
  console.log('Plugin Portal unavailable for the disabled React Native formatter.');
  replace('build.gradle.kts', '  alias(libs.plugins.ktfmt).apply(true)', '');
  replace('build.gradle.kts', /tasks\.named\("ktfmtCheck"\)[\s\S]*?enabled = false \} \}/, '');
  for (const sub of [
    'settings-plugin',
    'shared',
    'shared-testutil',
    'react-native-gradle-plugin',
  ]) {
    replace(sub + '/build.gradle.kts', '  alias(libs.plugins.ktfmt)', '');
  }
} else {
  throw new Error('Unknown build tool');
}
