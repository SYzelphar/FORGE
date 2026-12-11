// The settings page gets exactly three named functions; no Node, no ipcRenderer (ADR-029).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("forgeSettings", {
  status: () => ipcRenderer.invoke("settings:status"),
  save: (key) => ipcRenderer.invoke("settings:save", key),
  clear: () => ipcRenderer.invoke("settings:clear"),
});
