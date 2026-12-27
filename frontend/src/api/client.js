import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api/v1";
const CSRF_COOKIE_NAME = "documind_csrf_token";
const MUTATING_METHODS = new Set(["post", "put", "patch", "delete"]);

let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

function getCookieValue(name) {
  const prefix = `${name}=`;
  const parts = document.cookie ? document.cookie.split("; ") : [];
  for (const part of parts) {
    if (part.startsWith(prefix)) {
      return decodeURIComponent(part.slice(prefix.length));
    }
  }
  return "";
}

/**
 * Shared Axios HTTP client configured for credentialed HttpOnly cookie auth + CSRF protection.
 * No JWT tokens are stored in localStorage.
 */
const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 45000,
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.request.use(
  (config) => {
    const method = (config.method || "get").toLowerCase();
    if (MUTATING_METHODS.has(method)) {
      const csrfToken = getCookieValue(CSRF_COOKIE_NAME);
      if (csrfToken) {
        config.headers["X-CSRF-Token"] = csrfToken;
      }
    }
    return config;
  },
  (error) => Promise.reject(error)
);

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const isCanceled =
      axios.isCancel(error) ||
      error?.code === "ERR_CANCELED" ||
      error?.name === "CanceledError";

    if (isCanceled) {
      return Promise.reject({
        status: null,
        code: "request_canceled",
        isCanceled: true,
        isTimeout: false,
        message: "Request was canceled.",
        raw: error,
      });
    }

    const isTimeout =
      error?.code === "ECONNABORTED" ||
      /timeout of \d+ms exceeded/i.test(error?.message || "");

    const statusCode = error?.response?.status ?? (isTimeout ? 504 : null);
    const requestUrl = error?.config?.url || "";
    const isAuthProbe =
      requestUrl.includes("/auth/login") ||
      requestUrl.includes("/auth/register") ||
      requestUrl.includes("/auth/me");

    if (statusCode === 401 && !isAuthProbe && unauthorizedHandler) {
      unauthorizedHandler();
    }

    const detail = error?.response?.data?.detail;
    const message = isTimeout
      ? "The request timed out while waiting for a response. Please try again."
      : error?.response?.data?.error?.message ||
        (typeof detail === "string" ? detail : null) ||
        error?.message ||
        "An unexpected network error occurred.";

    return Promise.reject({
      status: statusCode,
      code:
        error?.response?.data?.error?.code ??
        (isTimeout ? "request_timeout" : "network_error"),
      isCanceled: false,
      isTimeout,
      message,
      details: error?.response?.data?.error?.details ?? null,
      raw: error,
    });
  }
);

export default apiClient;
