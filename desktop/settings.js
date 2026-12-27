// Settings page logic. It talks to the shell only through window.forgeSettings (settings-preload.cjs).
const HELP = {
  gemini: { name: "Gemini", company: "Google", where: "aistudio.google.com/apikey" },
  openai: { name: "OpenAI", company: "OpenAI", where: "platform.openai.com/api-keys" },
  anthropic: { name: "Anthropic", company: "Anthropic", where: "platform.claude.com/keys/api-keys" },
};
const element = (id) => document.getElementById(id);
const [statusLine, provider, key, keyHelp, model, saveButton, clearButton] =
  ["status", "provider", "key", "key-help", "model", "save", "clear"].map(element);
let state = null;

/** Show the selected provider: what is saved for it, and whether it is the one in use. */
function show() {
  const chosen = provider.value;
  const { name, company, where } = HELP[chosen];
  const saved = state.providers[chosen];
  key.value = "";
  key.placeholder = saved.hasKey ? "Saved. Paste a new key to replace it" : "Paste your key";
  keyHelp.textContent = `Get one at ${where}. It is stored encrypted by your operating system and only ever sent to ${company}.`;
  model.value = saved.model;
  saveButton.disabled = !state.secureStorage;
  clearButton.disabled = !saved.hasKey;
  if (!state.secureStorage) statusLine.textContent = "This system offers no secure storage, so FORGE cannot keep a key here.";
  else if (!saved.hasKey) statusLine.textContent = `No ${name} key saved yet.`;
  else if (state.provider === chosen) statusLine.textContent = `FORGE is using your ${name} key.`;
  else statusLine.textContent = `Your ${name} key is saved. Save to switch FORGE to it.`;
}

async function run(action, busyText) {
  provider.disabled = saveButton.disabled = clearButton.disabled = true;
  statusLine.textContent = busyText;
  try {
    state = await action();
    show();
  } catch (error) {
    statusLine.textContent = String(error.message || error).replace(/^Error invoking remote method '[^']+': (Error: )?/, "");
    saveButton.disabled = false;
    clearButton.disabled = !state.providers[provider.value].hasKey;
  } finally {
    provider.disabled = false;
  }
}

element("form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(() => window.forgeSettings.save({ provider: provider.value, key: key.value, model: model.value }), "Saving and restarting FORGE...");
});
clearButton.addEventListener("click", () => run(() => window.forgeSettings.clear(provider.value), "Removing the key..."));
provider.addEventListener("change", show);
window.forgeSettings.status().then((status) => {
  state = status;
  provider.value = status.provider;
  show();
});
