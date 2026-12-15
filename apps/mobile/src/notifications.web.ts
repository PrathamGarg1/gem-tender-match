// The web app uses foreground polling. Native push credentials never enter the browser.
export function useNotificationRouting(): void {}
export function usePushRecovery(): void {}
export async function readPushState(): Promise<'unavailable'> {
  return 'unavailable';
}
export async function enableNotifications(): Promise<'unavailable'> {
  return 'unavailable';
}
export function onPushStateChange() {
  return () => {};
}
export async function registerForJobNotifications(): Promise<'unsupported'> {
  return 'unsupported';
}
export async function revokeJobNotifications(): Promise<boolean> {
  return true;
}
