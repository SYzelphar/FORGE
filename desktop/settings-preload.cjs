// The settings page gets exactly three named functions; no Node, no ipcRenderer (ADR-029).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("forgeSettings", {
  status: () => ipcRenderer.invoke("settings:status"),
  save: (request) => ipcRenderer.invoke("settings:save", request),
  clear: (provider) => ipcRenderer.invoke("settings:clear", provider),
});
