// Typed client for the FastAPI backend. These types mirror backend/app/schemas.py.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// --- Login session -------------------------------------------------------------------------
// The backend returns a random session token on sign-up / login. We keep it in localStorage
// and send it as "Authorization: Bearer <token>" on every request.

const TOKEN_KEY = "docchat.token";

export function getToken(): string | null {
  return typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Logged out or session expired: forget the token and go to the login page. */
function handleUnauthorized() {
  setToken(null);
  // A full page load (not router.push) on purpose: it throws away everything the previous
  // user had in memory, so none of their chats linger on screen.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  if (window.location.pathname !== "/login") window.location.assign("/login");
}

export interface User {
  id: string;
  email: string;
  created_at: string;
  is_admin: boolean;
}

export interface AdminUser extends User {
  num_documents: number;
  num_conversations: number;
}

interface AuthResponse {
  token: string;
  user: User;
}

export type DocumentStatus = "queued" | "processing" | "ready" | "failed";

export interface DocumentInfo {
  id: string;
  filename: string;
  size_bytes: number;
  status: DocumentStatus;
  num_chunks: number;
  error: string | null;
  created_at: string;
}

export interface Source {
  index: number;
  document_id: string;
  filename: string;
  page: number | null;
  text: string;
  score: number;
}

export interface ChatMessage {
  id?: number;
  role: "user" | "assistant";
  content: string;
  sources?: Source[] | null;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { ...authHeaders(), ...init?.headers },
  });
  if (res.status === 401 && !path.startsWith("/api/auth/")) handleUnauthorized();
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed (${res.status})`);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

function sendCredentials(path: string, email: string, password: string) {
  return request<AuthResponse>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  }).then((res) => {
    setToken(res.token);
    return res.user;
  });
}

export const auth = {
  register: (email: string, password: string) =>
    sendCredentials("/api/auth/register", email, password),
  login: (email: string, password: string) => sendCredentials("/api/auth/login", email, password),
  me: () => request<User>("/api/auth/me"),
  logout: async () => {
    await request<void>("/api/auth/logout", { method: "POST" }).catch(() => {});
    setToken(null);
  },
};

export const admin = {
  listUsers: () => request<AdminUser[]>("/api/admin/users"),
  deleteUser: (id: string) => request<void>(`/api/admin/users/${id}`, { method: "DELETE" }),
};

export const api = {
  listDocuments: () => request<DocumentInfo[]>("/api/documents"),
  uploadDocument: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<DocumentInfo>("/api/documents", { method: "POST", body: form });
  },
  deleteDocument: (id: string) => request<void>(`/api/documents/${id}`, { method: "DELETE" }),
  listConversations: () => request<Conversation[]>("/api/conversations"),
  getMessages: (conversationId: string) =>
    request<ChatMessage[]>(`/api/conversations/${conversationId}/messages`),
  deleteConversation: (id: string) =>
    request<void>(`/api/conversations/${id}`, { method: "DELETE" }),
};

export interface ChatHandlers {
  onMeta: (conversationId: string) => void;
  onSources: (sources: Source[]) => void;
  onToken: (text: string) => void;
  onDone: () => void;
  onError: (message: string) => void;
}

/**
 * POST /api/chat and read the Server-Sent Events stream.
 * (EventSource only supports GET, so we parse the stream from fetch() by hand.)
 */
export async function streamChat(
  body: { question: string; conversation_id?: string | null; document_ids?: string[] | null },
  handlers: ChatHandlers,
): Promise<void> {
  const res = await fetch(`${API_URL}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(body),
  });
  if (res.status === 401) {
    handleUnauthorized();
    return;
  }
  if (!res.ok || !res.body) {
    const err = await res.json().catch(() => ({}));
    handlers.onError(err.detail ?? `Request failed (${res.status})`);
    return;
  }

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    // Events are separated by a blank line; the last piece may be incomplete.
    const events = buffer.split("\n\n");
    buffer = events.pop() ?? "";
    for (const raw of events) {
      let event = "message";
      let data = "";
      for (const line of raw.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      const payload = data ? JSON.parse(data) : {};
      if (event === "meta") handlers.onMeta(payload.conversation_id);
      else if (event === "sources") handlers.onSources(payload);
      else if (event === "token") handlers.onToken(payload.text);
      else if (event === "done") handlers.onDone();
      else if (event === "error") handlers.onError(payload.detail);
    }
  }
}
