import apiClient from "./client";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api/v1";
// Coordinated with backend RAG_REQUEST_DEADLINE_SECONDS (70s) + network response buffer.
export const CHAT_REQUEST_TIMEOUT_MS = 85000;
// Coordinated with backend SUMMARY_REQUEST_DEADLINE_SECONDS (150s) + response buffer.
export const SUMMARY_REQUEST_TIMEOUT_MS = 165000;

export const healthApi = {
  check: (probeDb = false) =>
    apiClient.get("/health", { params: { probe_db: probeDb } }),
};

export const authApi = {
  login: (payload) => apiClient.post("/auth/login", payload),
  register: (payload) => apiClient.post("/auth/register", payload),
  logout: () => apiClient.post("/auth/logout"),
  me: () => apiClient.get("/auth/me"),
  updateProfile: (payload) => apiClient.patch("/auth/me", payload),
};

export const documentsApi = {
  list: (params) => apiClient.get("/documents", { params }),
  get: (documentId) => apiClient.get(`/documents/${documentId}`),
  upload: (file, onUploadProgress) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient.post("/documents/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
      onUploadProgress,
    });
  },
  remove: (documentId) => apiClient.delete(`/documents/${documentId}`),
  index: (documentId, forceReindex = false) =>
    apiClient.post(`/documents/${documentId}/index`, null, {
      params: { force_reindex: forceReindex },
    }),
  summarize: (documentId, payload, config = {}) =>
    apiClient.post(`/documents/${documentId}/summary`, payload, {
      timeout: SUMMARY_REQUEST_TIMEOUT_MS,
      ...config,
    }),
  insights: (documentId, payload) =>
    apiClient.post(`/documents/${documentId}/insights`, payload),
  suggestedQuestions: (documentId, payload) =>
    apiClient.post(`/documents/${documentId}/suggested-questions`, payload),
  compare: (payload) => apiClient.post("/documents/compare", payload),
  fileUrl: (documentId) => `${API_BASE_URL}/documents/${documentId}/file`,
};

export const chatApi = {
  listSessions: () => apiClient.get("/chat/sessions"),
  createSession: (payload = {}) => apiClient.post("/chat/sessions", payload),
  getSession: (sessionId) => apiClient.get(`/chat/sessions/${sessionId}`),
  renameSession: (sessionId, payload) =>
    apiClient.patch(`/chat/sessions/${sessionId}`, payload),
  deleteSession: (sessionId) => apiClient.delete(`/chat/sessions/${sessionId}`),
  sendSessionMessage: (sessionId, payload, config = {}) =>
    apiClient.post(`/chat/sessions/${sessionId}/messages`, payload, {
      timeout: CHAT_REQUEST_TIMEOUT_MS,
      ...config,
    }),
  ask: (payload, config = {}) =>
    apiClient.post("/chat/ask", payload, {
      timeout: CHAT_REQUEST_TIMEOUT_MS,
      ...config,
    }),
  askAll: (payload, config = {}) =>
    apiClient.post("/chat/ask-all", payload, {
      timeout: CHAT_REQUEST_TIMEOUT_MS,
      ...config,
    }),
};

export const collectionsApi = {
  list: () => apiClient.get("/collections"),
  create: (payload) => apiClient.post("/collections", payload),
  update: (collectionId, payload) =>
    apiClient.patch(`/collections/${collectionId}`, payload),
  remove: (collectionId) => apiClient.delete(`/collections/${collectionId}`),
};
