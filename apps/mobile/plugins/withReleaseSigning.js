const { withAppBuildGradle } = require('expo/config-plugins');

// Signs local release builds with an upload keystore given as Gradle properties
// (usually ORG_GRADLE_PROJECT_* environment variables, so passwords stay off the
// command line). Without them the template's behaviour is unchanged, which keeps
// EAS-managed signing working.
const RELEASE_CONFIG = `
        release {
            if (findProperty('ONBUSINESS_UPLOAD_STORE_FILE')) {
                storeFile file(findProperty('ONBUSINESS_UPLOAD_STORE_FILE'))
                storePassword findProperty('ONBUSINESS_UPLOAD_STORE_PASSWORD')
                keyAlias findProperty('ONBUSINESS_UPLOAD_KEY_ALIAS')
                keyPassword findProperty('ONBUSINESS_UPLOAD_KEY_PASSWORD')
            }
        }`;

const DEBUG_CONFIG = /(signingConfigs \{\s*debug \{[^}]*\})/;
const RELEASE_USES_DEBUG = /(release \{[^{}]*?)signingConfig signingConfigs\.debug/;

module.exports = function withReleaseSigning(config) {
  return withAppBuildGradle(config, (mod) => {
    let gradle = mod.modResults.contents;
    if (gradle.includes('ONBUSINESS_UPLOAD_STORE_FILE')) return mod;
    if (!DEBUG_CONFIG.test(gradle) || !RELEASE_USES_DEBUG.test(gradle)) {
      throw new Error(
        'withReleaseSigning: app/build.gradle no longer matches the expected template.',
      );
    }
    gradle = gradle.replace(DEBUG_CONFIG, `$1${RELEASE_CONFIG}`);
    gradle = gradle.replace(
      RELEASE_USES_DEBUG,
      "$1signingConfig findProperty('ONBUSINESS_UPLOAD_STORE_FILE') ? signingConfigs.release : signingConfigs.debug",
    );
    mod.modResults.contents = gradle;
    return mod;
  });
};
