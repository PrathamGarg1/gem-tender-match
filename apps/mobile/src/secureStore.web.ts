/** Web preview only. Never write seller answers or job tokens to browser storage. */
const session = new Map<string, string>();
export const AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY = 1;
export async function getItemAsync(key: string): Promise<string | null> {
  return session.get(key) ?? null;
}
export async function setItemAsync(key: string, value: string): Promise<void> {
  session.set(key, value);
}
export async function deleteItemAsync(key: string): Promise<void> {
  session.delete(key);
}
