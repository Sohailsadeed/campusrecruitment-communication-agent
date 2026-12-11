import axios from "axios";

const baseURL =
  (import.meta.env.VITE_API_URL as string | undefined) ||
  "http://localhost:8000";

export const apiClient = axios.create({
  baseURL,
  timeout: 120000,
});

/** Resolve a backend-relative media path (e.g. /api/technical/audio/x.webm) against the API host. */
export function mediaUrl(path?: string | null): string | undefined {
  if (!path) return undefined;
  if (/^(https?:|blob:|data:)/i.test(path)) return path;
  const base = (localStorage.getItem("speakflow_api_url") || baseURL).replace(/\/+$/, "");
  return `${base}${path.startsWith("/") ? "" : "/"}${path}`;
}
apiClient.interceptors.request.use((config) => {
  const customUrl = localStorage.getItem("speakflow_api_url");
  if (customUrl) {
    config.baseURL = customUrl;
  }
  const token = localStorage.getItem("speakflow_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 401) {
      localStorage.removeItem("speakflow_token");
    }
    return Promise.reject(error);
  }
);
