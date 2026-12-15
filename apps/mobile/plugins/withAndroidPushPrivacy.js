const { withAndroidManifest, AndroidConfig } = require('expo/config-plugins');

// FCM's explicit getToken still works after the seller grants permission. No automatic
// token registration on install, no Analytics, and no Advertising ID collection.
module.exports = function withAndroidPushPrivacy(config) {
  return withAndroidManifest(config, (mod) => {
    const app = AndroidConfig.Manifest.getMainApplicationOrThrow(mod.modResults);
    for (const key of [
      'firebase_messaging_auto_init_enabled',
      'firebase_analytics_collection_enabled',
      'google_analytics_adid_collection_enabled',
    ]) {
      AndroidConfig.Manifest.addMetaDataItemToMainApplication(app, key, 'false');
    }
    return mod;
  });
};
