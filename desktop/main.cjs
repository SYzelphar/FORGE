// FORGE desktop shell (ADR-029): starts the backend, shows FORGE's UI in a window, keeps the API key in Settings.
//
// Per launch it picks a free port on 127.0.0.1 and a random token. The backend only answers /api requests that
// carry the token; the shell gives it to its own window as an HttpOnly, SameSite=Strict cookie, so no other
// program or browser tab on the machine can use this backend. The LLM keys (Gemini, OpenAI, Anthropic) are stored
// encrypted with the OS keychain (Electron safeStorage); only the chosen provider's key is passed to the backend,
// in its environment. No key is ever written in clear.
const { app, BrowserWindow, Menu, dialog, ipcMain, safeStorage, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const isDev = !app.isPackaged;
const userData = app.getPath("userData");
const settingsFile = path.join(userData, "settings.json");
const logFile = path.join(userData, "backend.log");

let backend = null;
let port = null;
let token = null;
let mainWindow = null;
let settingsWindow = null;
let quitting = false;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port: chosen } = server.address();
      server.close(() => resolve(chosen));
    });
  });
}

// --- Settings: the chosen provider, its model, and one key per provider, encrypted at rest ----------
// FORGE 0.2.0 and earlier wrote only `geminiKey`; that name stays, so an existing key keeps working.
const PROVIDERS = {
  gemini: { name: "Gemini", key: "geminiKey", model: "geminiModel", keyVariable: "GEMINI_API_KEY", modelVariable: "FORGE_GEMINI_MODEL" },
  openai: { name: "OpenAI", key: "openaiKey", model: "openaiModel", keyVariable: "OPENAI_API_KEY", modelVariable: "FORGE_OPENAI_MODEL" },
  anthropic: { name: "Anthropic", key: "anthropicKey", model: "anthropicModel", keyVariable: "ANTHROPIC_API_KEY", modelVariable: "FORGE_ANTHROPIC_MODEL" },
};

function loadSettings() {
  try {
    const stored = JSON.parse(fs.readFileSync(settingsFile, "utf8"));
    if (stored && typeof stored === "object") return { ...stored, provider: Object.hasOwn(PROVIDERS, stored.provider) ? stored.provider : "gemini" };
  } catch {
    // no settings yet, or unreadable: start fresh
  }
  return { provider: "gemini" };
}

function writeSettings(settings) {
  fs.mkdirSync(userData, { recursive: true });
  fs.writeFileSync(settingsFile, JSON.stringify(settings), { encoding: "utf8", mode: 0o600 });
}

function loadKey(settings, provider) {
  try {
    const stored = settings[PROVIDERS[provider].key];
    if (stored && safeStorage.isEncryptionAvailable()) return safeStorage.decryptString(Buffer.from(stored, "base64"));
  } catch {
    // encrypted by another user or machine: treat as "no key"
  }
  return null;
}

// --- Backend lifecycle -----------------------------------------------------------------------------
function backendCommand() {
  if (isDev) {
    // Development: run the backend from the repository's virtual environment.
    const repo = path.resolve(__dirname, "..");
    return {
      command: path.join(repo, "backend", ".venv", "Scripts", "python.exe"),
      args: [path.join(repo, "backend", "desktop_main.py")],
      cwd: path.join(repo, "backend"),
      frontend: path.join(repo, "frontend", "dist"),
    };
  }
  return {
    command: path.join(process.resourcesPath, "forge-backend", "forge-backend.exe"),
    args: [],
    cwd: userData,
    frontend: path.join(process.resourcesPath, "frontend"),
  };
}

async function startBackend() {
  port = await freePort();
  token = crypto.randomBytes(32).toString("hex");
  const { command, args, cwd, frontend } = backendCommand();
  const env = {
    ...process.env,
    FORGE_PORT: String(port),
    FORGE_API_TOKEN: token,
    FORGE_DATA_DIR: path.join(userData, "data"),
    HF_HOME: path.join(userData, "models"),
    FORGE_FRONTEND_DIR: frontend,
    FORGE_IGNORE_DOTENV: "1", // only this environment configures the desktop backend
    FORGE_DESKTOP: "1",
  };
  // Only Settings decides which provider is used: keys and addresses that other tools left in the user's
  // environment (OPENAI_API_KEY, ANTHROPIC_BASE_URL...) must not reach the backend.
  for (const name of Object.keys(env)) if (/^(GEMINI|OPENAI|ANTHROPIC)_/i.test(name)) delete env[name];
  const settings = loadSettings();
  const provider = PROVIDERS[settings.provider];
  env.FORGE_LLM_PROVIDER = settings.provider;
  const key = loadKey(settings, settings.provider);
  if (key) env[provider.keyVariable] = key;
  delete env[provider.modelVariable];
  if (settings[provider.model]) env[provider.modelVariable] = settings[provider.model];

  fs.mkdirSync(userData, { recursive: true });
  const log = fs.createWriteStream(logFile, { flags: "a" });
  log.write(`\n--- ${new Date().toISOString()} starting backend on 127.0.0.1:${port}\n`);
  const child = spawn(command, args, { cwd, env, windowsHide: true });
  backend = child;
  child.stdout.pipe(log);
  child.stderr.pipe(log);
  child.on("exit", (code) => {
    if (backend === child) backend = null;
    if (!quitting && child.expectedExit !== true) {
      dialog.showErrorBox("FORGE stopped", `The FORGE backend exited (code ${code}). Details are in:\n${logFile}`);
      app.quit();
    }
  });

  for (let i = 0; i < 240; i++) { // up to 2 minutes (the first start also unpacks Python's imports)
    if (backend !== child) throw new Error("The backend exited while starting.");
    try {
      if ((await fetch(`http://127.0.0.1:${port}/api/health`)).ok) return;
    } catch {
      // not listening yet
    }
    await sleep(500);
  }
  throw new Error("The backend did not start within 2 minutes.");
}

function stopBackend() {
  if (backend) {
    backend.expectedExit = true;
    backend.kill();
    backend = null;
  }
}

async function showApp() {
  // The token reaches only this window, as a cookie the page cannot read (HttpOnly) or send cross-site.
  await session.defaultSession.cookies.set({
    url: `http://127.0.0.1:${port}`, name: "forge_token", value: token, httpOnly: true, sameSite: "strict",
  });
  await mainWindow.loadURL(`http://127.0.0.1:${port}/`);
}

async function restartBackend() {
  stopBackend();
  await mainWindow.loadFile(path.join(__dirname, "loading.html"));
  await startBackend();
  await showApp();
}

// --- Windows ---------------------------------------------------------------------------------------
const lockedDown = { contextIsolation: true, sandbox: true, nodeIntegration: false };

function guardNavigation(win, allowed) {
  // Links open in the user's browser; the window itself never leaves FORGE.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (!allowed(url)) event.preventDefault();
  });
}

function openSettings() {
  if (settingsWindow) {
    settingsWindow.focus();
    return;
  }
  settingsWindow = new BrowserWindow({
    width: 560, height: 600, parent: mainWindow, modal: false, resizable: false, title: "FORGE Settings",
    backgroundColor: "#0d1117", autoHideMenuBar: true,
    webPreferences: { ...lockedDown, preload: path.join(__dirname, "settings-preload.cjs") },
  });
  guardNavigation(settingsWindow, () => false);
  settingsWindow.on("closed", () => { settingsWindow = null; });
  settingsWindow.loadFile(path.join(__dirname, "settings.html"));
}

function fromSettings(event) {
  // Only the local settings page may change the keys.
  return settingsWindow && event.sender === settingsWindow.webContents;
}

function settingsStatus() {
  // Which keys exist, never the keys themselves.
  const settings = loadSettings();
  const providers = {};
  for (const [id, provider] of Object.entries(PROVIDERS)) {
    providers[id] = { hasKey: Boolean(loadKey(settings, id)), model: settings[provider.model] || "" };
  }
  return { provider: settings.provider, providers, secureStorage: safeStorage.isEncryptionAvailable() };
}

ipcMain.handle("settings:status", (event) => {
  if (!fromSettings(event)) throw new Error("not allowed");
  return settingsStatus();
});
ipcMain.handle("settings:save", async (event, request) => {
  if (!fromSettings(event)) throw new Error("not allowed");
  const { provider: id, key, model } = request || {};
  if (!Object.hasOwn(PROVIDERS, id)) throw new Error("Choose a provider.");
  const provider = PROVIDERS[id];
  const settings = loadSettings();
  const newKey = String(key || "").trim();
  if (newKey) {
    if (newKey.length < 10 || newKey.length > 300 || /\s/.test(newKey)) throw new Error("That does not look like an API key.");
    if (!safeStorage.isEncryptionAvailable()) throw new Error("This system offers no secure storage for the key.");
    settings[provider.key] = safeStorage.encryptString(newKey).toString("base64");
  } else if (!loadKey(settings, id)) {
    throw new Error(`Paste your ${provider.name} API key first.`);
  }
  const newModel = String(model || "").trim();
  if (newModel && !/^[\w.:/-]{1,100}$/.test(newModel)) throw new Error("That does not look like a model name.");
  settings[provider.model] = newModel || undefined; // undefined is left out of the file: FORGE's default
  settings.provider = id;
  writeSettings(settings);
  await restartBackend();
  return settingsStatus();
});
ipcMain.handle("settings:clear", async (event, id) => {
  if (!fromSettings(event)) throw new Error("not allowed");
  if (!Object.hasOwn(PROVIDERS, id)) throw new Error("Choose a provider.");
  const settings = loadSettings();
  delete settings[PROVIDERS[id].key];
  writeSettings(settings);
  if (id === settings.provider) await restartBackend();
  return settingsStatus();
});

function buildMenu() {
  const template = [
    {
      label: "FORGE",
      submenu: [
        { label: "Settings...", accelerator: "CmdOrCtrl+,", click: openSettings },
        { label: "Open data folder", click: () => shell.openPath(path.join(userData, "data")) },
        { label: "Open backend log", click: () => shell.openPath(logFile) },
        { type: "separator" },
        { role: "quit" },
      ],
    },
    { role: "editMenu" },
    {
      label: "View",
      submenu: [{ role: "reload" }, { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { type: "separator" },
        { role: "togglefullscreen" }, ...(isDev ? [{ role: "toggleDevTools" }] : [])],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function main() {
  buildMenu();
  mainWindow = new BrowserWindow({
    width: 1440, height: 900, minWidth: 1000, minHeight: 640, title: "FORGE", backgroundColor: "#0d1117",
    // Packaged builds take the icon from the .exe (build/icon.ico); development needs it set here.
    ...(isDev ? { icon: path.join(__dirname, "build", "icon.png") } : {}),
    webPreferences: lockedDown,
  });
  guardNavigation(mainWindow, (url) => url.startsWith(`http://127.0.0.1:${port}/`));
  mainWindow.on("closed", () => { mainWindow = null; });
  await mainWindow.loadFile(path.join(__dirname, "loading.html"));
  try {
    await startBackend();
  } catch (error) {
    dialog.showErrorBox("FORGE could not start", `${error.message}\n\nDetails are in:\n${logFile}`);
    app.quit();
    return;
  }
  await showApp();
  const settings = loadSettings();
  if (!loadKey(settings, settings.provider)) openSettings(); // first run: ask for the key (everything except investigations works without it)
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });
  app.whenReady().then(main);
  app.on("before-quit", () => { quitting = true; stopBackend(); });
  app.on("window-all-closed", () => app.quit());
}
