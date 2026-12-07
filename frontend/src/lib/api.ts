export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export async function apiFetch<T>(
  url: string,
  token: string,
  options: RequestInit = {}
): Promise<T> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
  };
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const mergedHeaders = {
    ...headers,
    ...(options.headers as Record<string, string> | undefined),
  };

  const res = await fetch(url, { ...options, headers: mergedHeaders });
  if (res.status === 401) {
    localStorage.removeItem("sd_token");
    localStorage.removeItem("sd_user");
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("sd:unauthorized"));
    }
  }
  if (!res.ok) {
    let msg = `Error HTTP ${res.status}`;
    let detail: unknown = null;
    try {
      const data = await res.json();
      detail = data?.detail ?? data;
      if (typeof data?.detail === "string") {
        msg = data.detail;
      } else if (data?.detail && typeof data.detail.message === "string") {
        msg = data.detail.message;
      } else if (typeof data?.message === "string") {
        msg = data.message;
      }
    } catch {
      // ignore json parse failure
    }
    throw new ApiError(res.status, msg, detail);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}
