import * as SecureStore from "expo-secure-store";

/// SecureStore is the OS keychain, which is the right home for a refresh token on a
/// phone. It can be unavailable (web preview, a locked device, a simulator without a
/// keychain), so every call falls back to an in-memory map for the life of the process
/// rather than throwing into a render.
const memory = new Map<string, string>();

export async function readItem(key: string): Promise<string | null> {
  if (memory.has(key)) return memory.get(key) ?? null;
  try {
    return await SecureStore.getItemAsync(key);
  } catch {
    return null;
  }
}

export async function writeItem(key: string, value: string): Promise<void> {
  memory.set(key, value);
  try {
    await SecureStore.setItemAsync(key, value);
  } catch {
    // The in-memory copy still keeps the current session working.
  }
}

export async function removeItem(key: string): Promise<void> {
  memory.delete(key);
  try {
    await SecureStore.deleteItemAsync(key);
  } catch {
    // Nothing stored is the desired end state either way.
  }
}
