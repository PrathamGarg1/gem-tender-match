const { withInfoPlist } = require('expo/config-plugins');

// expo-dev-client adds local-network discovery for the dev launcher, and the Expo template
// allows plain HTTP on the local network. Release builds talk only to the HTTPS API, so they
// drop both: App Review asks about an unexplained local-network prompt.
const DEV_ONLY_KEYS = ['NSBonjourServices', 'NSLocalNetworkUsageDescription'];

module.exports = function withIosReleaseInfoPlist(config, { release }) {
  if (!release) return config;
  return withInfoPlist(config, (mod) => {
    for (const key of DEV_ONLY_KEYS) delete mod.modResults[key];
    mod.modResults.NSAppTransportSecurity = { NSAllowsArbitraryLoads: false };
    return mod;
  });
};
