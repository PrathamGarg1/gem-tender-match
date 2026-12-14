const { withAppBuildGradle } = require('expo/config-plugins');

// Signs local release builds with an upload keystore given as Gradle properties
// (usually ORG_GRADLE_PROJECT_* environment variables, so passwords stay off the
// command line). With no local signing credentials, leave the release unsigned
// for managed signing. Never silently use a debug key for release artifacts.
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
    const localSigning =
      "if (findProperty('ONBUSINESS_UPLOAD_STORE_FILE')) { signingConfig signingConfigs.release }";
    if (gradle.includes('ONBUSINESS_UPLOAD_STORE_FILE')) {
      // A second prebuild may encounter a previously generated release block.
      mod.modResults.contents = gradle.replace(
        "signingConfig findProperty('ONBUSINESS_UPLOAD_STORE_FILE') ? signingConfigs.release : signingConfigs.debug",
        localSigning,
      );
      return mod;
    }
    if (!DEBUG_CONFIG.test(gradle) || !RELEASE_USES_DEBUG.test(gradle)) {
      throw new Error(
        'withReleaseSigning: app/build.gradle no longer matches the expected template.',
      );
    }
    gradle = gradle.replace(DEBUG_CONFIG, `$1${RELEASE_CONFIG}`);
    gradle = gradle.replace(RELEASE_USES_DEBUG, '$1' + localSigning);
    mod.modResults.contents = gradle;
    return mod;
  });
};
