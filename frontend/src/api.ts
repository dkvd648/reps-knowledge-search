export const API_URL = trimSlash(import.meta.env.VITE_API_URL || "http://localhost:8000");

function trimSlash(value: string): string {
  let end = value.length;
  while (end > 0 && value[end - 1] === "/") end -= 1;
  return value.slice(0, end);
}

export class ApiError extends Error {
  status: number;
  retryAfter: number | null;

  constructor(message: string, status: number, retryAfter: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

function detailOf(body: string): string {
  try {
    const parsed: unknown = JSON.parse(body);
    if (parsed && typeof parsed === "object" && "detail" in parsed && typeof parsed.detail === "string") {
      return parsed.detail;
    }
  } catch {
    return body;
  }
  return body;
}

function retryAfterOf(response: Response): number | null {
  const value = Number(response.headers.get("Retry-After"));
  return Number.isFinite(value) && value > 0 ? value : null;
}

export interface Company {
  id: string;
  name: string;
  description: string;
  user_count: number;
}

export interface Play {
  id: string;
  title: string;
  status?: string;
}

export interface User {
  id: string;
  username: string;
  display_name: string;
  role: string;
  segment: string;
  is_active: boolean;
  plays: Play[];
}

export interface DeskAsset {
  id: string;
  title: string;
  asset_type: string;
  file_name: string;
  thumbnail_url?: string | null;
}

export interface DeskPlay {
  id: string;
  title: string;
  status?: string;
  assets: DeskAsset[];
}

export interface DeskSubmission {
  id: string;
  title: string;
  submitted_at: string | null;
  submission_type: string;
  score: number | null;
  feedback: string;
}

export interface Desk {
  user_id: string;
  display_name: string;
  role: string;
  segment: string;
  play_count: number;
  submission_count: number;
  plays: DeskPlay[];
  submissions: DeskSubmission[];
}

export interface Citation {
  n: number;
  asset_title?: string;
  source_name?: string;
  source_url?: string;
  page?: number | null;
  section_title?: string | null;
  table_id?: string | null;
  timestamp_label?: string | null;
  speaker?: string | null;
  asset_type?: string;
  file_name?: string;
  citation_label?: string;
  snippet?: string;
  chunk_type?: string;
  thumbnail_url?: string | null;
}

export interface Recommendation {
  rep_id: string;
  prompt_title: string;
  prompt_type: string;
  play_title: string;
}

export interface TraceStep {
  step: string;
  title: string;
  latency_ms?: number;
  detail?: Record<string, unknown>;
}

export interface StreamHandlers {
  onMeta: (threadId: string) => void;
  onToken: (text: string) => void;
  onReplace: (text: string) => void;
  onCitations: (citations: Citation[]) => void;
  onRecommendations: (items: Recommendation[]) => void;
  onTrace: (step: TraceStep) => void;
  onDone: (route: string | null, traceId: string | null) => void;
  onError: (message: string) => void;
}

export async function getCompanies(): Promise<Company[]> {
  const response = await fetch(`${API_URL}/api/companies`);
  if (!response.ok) throw new ApiError("Could not load companies", response.status);
  return response.json();
}

export async function getUsers(companyId: string): Promise<User[]> {
  const response = await fetch(`${API_URL}/api/companies/${companyId}/users`);
  if (!response.ok) throw new ApiError("Could not load users", response.status);
  return response.json();
}

export async function getDesk(companyId: string, userId: string): Promise<Desk> {
  const response = await fetch(`${API_URL}/api/companies/${companyId}/users/${userId}/desk`);
  if (!response.ok) throw new ApiError("Could not load this rep", response.status);
  return response.json();
}

export function sourceHref(url: string | undefined): string | null {
  if (!url) return null;
  if (url.slice(0, 4) === "http") return url;
  return `${API_URL}${url}`;
}

export async function streamSearch(
  userId: string,
  companyId: string,
  query: string,
  threadId: string | null,
  handlers: StreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_URL}/api/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, company_id: companyId, query, thread_id: threadId }),
    signal,
  });
  if (!response.ok || !response.body) {
    const detail = await response.text();
    throw new ApiError(detailOf(detail) || "Search failed", response.status, retryAfterOf(response));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const chunk = await reader.read();
    if (chunk.done) break;
    buffer += decoder.decode(chunk.value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) dispatch(part, handlers);
  }
  if (buffer.trim()) dispatch(buffer, handlers);
}

function dispatch(block: string, handlers: StreamHandlers) {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.slice(0, 7) === "event: ") event = line.slice(7);
    else if (line.slice(0, 6) === "data: ") dataLines.push(line.slice(6));
  }
  if (!dataLines.length) return;
  const data = JSON.parse(dataLines.join("\n"));
  if (event === "meta") handlers.onMeta(data.thread_id);
  else if (event === "token") handlers.onToken(data.text || "");
  else if (event === "replace") handlers.onReplace(data.text || "");
  else if (event === "citations") handlers.onCitations(data.citations || []);
  else if (event === "recommendations") handlers.onRecommendations(data.items || []);
  else if (event === "trace") handlers.onTrace(data);
  else if (event === "done") handlers.onDone(data.route || null, data.trace_id || null);
  else if (event === "error") handlers.onError(data.message || "Search failed");
}

export async function sendFeedback(
  userId: string,
  companyId: string,
  traceId: string,
  vote: "up" | "down",
  correction: string,
) {
  await fetch(`${API_URL}/api/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: userId,
      company_id: companyId,
      trace_id: traceId,
      vote,
      correction: correction || null,
    }),
  });
}
