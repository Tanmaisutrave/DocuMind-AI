import apiClient from "./client";

/**
 * Dedicated API integration layer.
 * Backend endpoints for auth, documents, RAG chat, summaries, and collections
 * will connect here in subsequent phases without mixing UI or demo state.
 */

export const healthApi = {
  check: (probeDb = false) =>
    apiClient.get("/health", { params: { probe_db: probeDb } }),
};

export const authApi = {
  login: (payload) => apiClient.post("/auth/login", payload),
  register: (payload) => apiClient.post("/auth/register", payload),
  me: () => apiClient.get("/auth/me"),
  updateProfile: (payload) => apiClient.patch("/auth/me", payload),
};

export const documentsApi = {
  list: (params) => apiClient.get("/documents", { params }),
  get: (documentId) => apiClient.get(`/documents/${documentId}`),
  upload: (formData, onUploadProgress) =>
    apiClient.post("/documents/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
      onUploadProgress,
    }),
  remove: (documentId) => apiClient.delete(`/documents/${documentId}`),
};

export const chatApi = {
  listSessions: () => apiClient.get("/chat/sessions"),
  getSession: (sessionId) => apiClient.get(`/chat/sessions/${sessionId}`),
  ask: (payload) => apiClient.post("/chat/ask", payload),
  deleteSession: (sessionId) => apiClient.delete(`/chat/sessions/${sessionId}`),
};

export const summariesApi = {
  getForDocument: (documentId) => apiClient.get(`/summaries/${documentId}`),
  generate: (documentId, options) =>
    apiClient.post(`/summaries/${documentId}/generate`, options),
};

export const collectionsApi = {
  list: () => apiClient.get("/collections"),
  create: (payload) => apiClient.post("/collections", payload),
  update: (collectionId, payload) =>
    apiClient.patch(`/collections/${collectionId}`, payload),
  remove: (collectionId) => apiClient.delete(`/collections/${collectionId}`),
};
