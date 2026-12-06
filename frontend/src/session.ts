// Login session: the JWT from the auth service, sent with every gateway request.
//
// The token is kept in localStorage so a reload stays signed in. That is readable by
// any script on the page, which is acceptable for this app (no third-party scripts);
// an httpOnly cookie would be the stricter choice.

// The gateway. In development it's on its own port; in production (VITE_API_URL empty)
// the web server proxies it on the site's own address, so this is the page's origin.
const configuredApi = import.meta.env.VITE_API_URL ?? 'http://localhost:8080';
export const API_URL = new URL(configuredApi || '/', location.origin).href.replace(/\/$/, '');

const STORAGE_KEY = 'badgerland.session';

export type User = { id: number; email: string; role: 'user' | 'admin' };
export type Session = { token: string; expiresAt: number; user: User };

export function getSession(): Session | null {
  try {
    const s = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null') as Session | null;
    // Treat a token that expires within a minute as already expired.
    if (s && s.token && s.expiresAt - 60_000 > Date.now()) return s;
  } catch {
    // Corrupt entry: fall through and clear it.
  }
  localStorage.removeItem(STORAGE_KEY);
  return null;
}

export function signOut(): void {
  localStorage.removeItem(STORAGE_KEY);
  location.reload();
}

/** Thrown for 4xx/5xx responses; `detail` is the API's error message when it sent one. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail);
  }
}

async function errorFrom(res: Response): Promise<ApiError> {
  let detail = `Request failed (${res.status})`;
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === 'string') detail = body.detail;
    else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg).join('; ');
  } catch {
    // Not JSON.
  }
  return new ApiError(res.status, detail);
}

/** fetch() against the gateway with the session's token. A 401 means the session is over. */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const session = getSession();
  const headers = new Headers(init.headers);
  if (session) headers.set('Authorization', `Bearer ${session.token}`);
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (res.status === 401 && session) {
    signOut(); // expired or revoked: back to the login screen
  }
  if (!res.ok) throw await errorFrom(res);
  return res;
}

export async function apiJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await (await apiFetch(path, init)).json()) as T;
}

function postJson(path: string, body: unknown): Promise<Response> {
  return fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

export async function signIn(email: string, password: string): Promise<Session> {
  const res = await postJson('/auth/login', { email, password });
  if (!res.ok) throw await errorFrom(res);
  const body = (await res.json()) as { access_token: string; expires_in: number; user: User };
  const session: Session = {
    token: body.access_token,
    expiresAt: Date.now() + body.expires_in * 1000,
    user: { id: body.user.id, email: body.user.email, role: body.user.role },
  };
  localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  return session;
}

export async function register(email: string, password: string): Promise<void> {
  const res = await postJson('/auth/register', { email, password });
  if (!res.ok) throw await errorFrom(res);
}
