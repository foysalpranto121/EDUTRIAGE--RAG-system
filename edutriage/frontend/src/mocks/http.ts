import { delay, HttpResponse } from "msw";
import type { Paginated, Role } from "@/api/types";
import { getDb, type DbUser } from "./db";

export const BASE = ((import.meta.env.VITE_API_URL as string | undefined) ?? "/api/v1").replace(/\/$/, "");
export const u = (path: string) => `${BASE}/${path}`;

export const ACCESS_TTL_MS = 15 * 60_000;

export function issueTokens(user: DbUser) {
  return {
    access: `mock-access.${user.id}.${Date.now() + ACCESS_TTL_MS}`,
    refresh: `mock-refresh.${user.id}`,
  };
}

export function json<T>(data: T, status = 200) {
  return HttpResponse.json(data as never, { status });
}

export function apiError(status: number, code: string, message: string, field_errors?: Record<string, string[]>) {
  return HttpResponse.json({ code, message, field_errors }, { status });
}

export async function latency(min = 60, max = 200) {
  await delay(Math.round(min + Math.random() * (max - min)));
}

export function userFromRequest(request: Request): DbUser | null {
  const header = request.headers.get("Authorization") ?? "";
  const m = header.match(/^Bearer mock-access\.(\d+)\.(\d+)$/);
  if (!m) return null;
  if (Number(m[2]) < Date.now()) return null;
  return getDb().users.find((x) => x.id === Number(m[1])) ?? null;
}

type Guard = { user: DbUser; error?: undefined } | { user?: undefined; error: Response };

export function guard(request: Request, roles?: Role[]): Guard {
  const user = userFromRequest(request);
  if (!user) return { error: apiError(401, "not_authenticated", "Your session has expired. Please log in again.") };
  if (roles && !roles.includes(user.role) && user.role !== "admin") {
    return { error: apiError(403, "permission_denied", "You don't have access to this resource.") };
  }
  return { user };
}

export function paginate<T>(items: T[], request: Request, pageSize = 20): Paginated<T> {
  const url = new URL(request.url);
  const page = Math.max(1, Number(url.searchParams.get("page") ?? 1));
  const size = Number(url.searchParams.get("page_size") ?? pageSize);
  const start = (page - 1) * size;
  const results = items.slice(start, start + size);
  const base = `${url.origin}${url.pathname}`;
  return {
    count: items.length,
    next: start + size < items.length ? `${base}?page=${page + 1}` : null,
    previous: page > 1 ? `${base}?page=${page - 1}` : null,
    results,
  };
}

export function param(request: Request, name: string): string | null {
  return new URL(request.url).searchParams.get(name);
}

export function csv(rows: (string | number | boolean | null)[][], filename: string) {
  const text = rows
    .map((r) => r.map((c) => (c == null ? "" : /[",\n]/.test(String(c)) ? `"${String(c).replace(/"/g, '""')}"` : String(c))).join(","))
    .join("\n");
  return new HttpResponse(text, {
    status: 200,
    headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="${filename}"` },
  });
}
