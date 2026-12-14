// The browser preview uses foreground polling. Native push credentials never enter the browser.
export function useNotificationRouting(): void {}
export async function registerForJobNotifications(): Promise<'unsupported'> {
  return 'unsupported';
}
export async function revokeJobNotifications(): Promise<boolean> {
  return true;
}
