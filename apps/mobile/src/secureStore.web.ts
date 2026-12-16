import { OFFER_KEY } from './offer';
/** Web only. Never write seller answers or job tokens to browser storage. */
const session = new Map<string, string>();
export const AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY = 1;
export async function getItemAsync(key: string): Promise<string | null> {
  if (key === OFFER_KEY) return window.localStorage.getItem(key);
  return session.get(key) ?? null;
}
export async function setItemAsync(key: string, value: string): Promise<void> {
  if (key === OFFER_KEY) return window.localStorage.setItem(key, value);
  session.set(key, value);
}
export async function deleteItemAsync(key: string): Promise<void> {
  if (key === OFFER_KEY) {
    try {
      window.localStorage.removeItem(key);
    } catch {
      /* Private storage may be disabled. */
    }
    return;
  }
  session.delete(key);
}
