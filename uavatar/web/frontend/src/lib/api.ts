// Same-origin API client. Mutations carry the session-bound CSRF token from the readable cookie.
export type Problem = { code?: string; detail?: string; field_errors?: { field: string; message: string }[] }
export class ApiError extends Error {
  constructor(public status: number, public problem: Problem) { super(problem.detail || `HTTP ${status}`) }
}

function csrf(): string {
  const m = document.cookie.match(/(?:^|; )uavatar_csrf=([^;]+)/)
  return m ? decodeURIComponent(m[1]) : ''
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = opts.method || 'GET'
  const headers: Record<string, string> = {}
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') headers['X-CSRF-Token'] = csrf()
  let r: Response
  try {
    r = await fetch('/api/v1' + path, { method, headers, credentials: 'include', body: opts.body === undefined ? undefined : JSON.stringify(opts.body) })
  } catch {
    throw new ApiError(0, { code: 'NETWORK', detail: 'The UAvatar service is not reachable right now.' })
  }
  if (r.status === 204) return undefined as T
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new ApiError(r.status, data)
  return data as T
}

export function fieldError(e: unknown, field: string): string | undefined {
  return e instanceof ApiError ? e.problem.field_errors?.find(f => f.field === field)?.message : undefined
}
