import axios from "axios";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api/v1";

/**
 * Shared Axios HTTP client configured for the DocuMind AI backend.
 * Authentication tokens and normalized error handling are wired centrally.
 */
const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem("documind_access_token");
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const message =
      error?.response?.data?.error?.message ||
      error?.response?.data?.detail ||
      error?.message ||
      "An unexpected network error occurred.";

    return Promise.reject({
      status: error?.response?.status ?? null,
      code: error?.response?.data?.error?.code ?? "network_error",
      message,
      raw: error,
    });
  }
);

export default apiClient;
