// FORGE desktop shell (ADR-029): starts the backend, shows FORGE's UI in a window, keeps the API key in Settings.
//
// Per launch it picks a free port on 127.0.0.1 and a random token. The backend only answers /api requests that
// carry the token; the shell gives it to its own window as an HttpOnly, SameSite=Strict cookie, so no other
// program or browser tab on the machine can use this backend. The Gemini key is stored encrypted with the OS
// keychain (Electron safeStorage) and passed to the backend in its environment; it is never written in clear.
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

// --- Settings: the Gemini key, encrypted at rest -------------------------------------------------
function loadKey() {
  try {
    const stored = JSON.parse(fs.readFileSync(settingsFile, "utf8"));
    if (stored.geminiKey && safeStorage.isEncryptionAvailable()) {
      return safeStorage.decryptString(Buffer.from(stored.geminiKey, "base64"));
    }
  } catch {
    // no settings yet, or unreadable: treat as "no key"
  }
  return null;
}

function saveKey(key) {
  const data = {};
  if (key) {
    if (!safeStorage.isEncryptionAvailable()) throw new Error("This system offers no secure storage for the key.");
    data.geminiKey = safeStorage.encryptString(key).toString("base64");
  }
  fs.mkdirSync(userData, { recursive: true });
  fs.writeFileSync(settingsFile, JSON.stringify(data), { encoding: "utf8", mode: 0o600 });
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
  delete env.GEMINI_API_KEY;
  const key = loadKey();
  if (key) env.GEMINI_API_KEY = key;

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
    width: 560, height: 420, parent: mainWindow, modal: false, resizable: false, title: "FORGE Settings",
    backgroundColor: "#0d1117", autoHideMenuBar: true,
    webPreferences: { ...lockedDown, preload: path.join(__dirname, "settings-preload.cjs") },
  });
  guardNavigation(settingsWindow, () => false);
  settingsWindow.on("closed", () => { settingsWindow = null; });
  settingsWindow.loadFile(path.join(__dirname, "settings.html"));
}

function fromSettings(event) {
  // Only the local settings page may change the key.
  return settingsWindow && event.sender === settingsWindow.webContents;
}

ipcMain.handle("settings:status", (event) => {
  if (!fromSettings(event)) throw new Error("not allowed");
  return { hasKey: Boolean(loadKey()), secureStorage: safeStorage.isEncryptionAvailable() };
});
ipcMain.handle("settings:save", async (event, key) => {
  if (!fromSettings(event)) throw new Error("not allowed");
  const trimmed = String(key || "").trim();
  if (trimmed.length < 10 || trimmed.length > 200 || /\s/.test(trimmed)) throw new Error("That does not look like an API key.");
  saveKey(trimmed);
  await restartBackend();
  return { hasKey: true };
});
ipcMain.handle("settings:clear", async (event) => {
  if (!fromSettings(event)) throw new Error("not allowed");
  saveKey(null);
  await restartBackend();
  return { hasKey: false };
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
  if (!loadKey()) openSettings(); // first run: ask for the key (everything except investigations works without it)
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
