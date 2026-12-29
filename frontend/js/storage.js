/** Settings of this browser. Storage can be blocked, then they last until the page is closed. */

const memory = new Map();

export function read(key) {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return memory.get(key) || "";
  }
}

export function write(key, value) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    memory.set(key, value);
  }
}
