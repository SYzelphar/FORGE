// Settings page logic. It talks to the shell only through window.forgeSettings (settings-preload.cjs).
const statusLine = document.getElementById("status");
const input = document.getElementById("key");
const saveButton = document.getElementById("save");
const clearButton = document.getElementById("clear");

function show(state) {
  if (!state.secureStorage) {
    statusLine.textContent = "This system offers no secure storage, so FORGE cannot keep a key here.";
    saveButton.disabled = true;
    return;
  }
  statusLine.textContent = state.hasKey ? "A key is saved." : "No key saved yet.";
  clearButton.disabled = !state.hasKey;
}

async function run(action, busyText) {
  saveButton.disabled = clearButton.disabled = true;
  statusLine.textContent = busyText;
  try {
    show({ ...(await action()), secureStorage: true });
    input.value = "";
  } catch (error) {
    statusLine.textContent = String(error.message || error).replace(/^Error invoking remote method '[^']+': (Error: )?/, "");
    saveButton.disabled = false;
  }
}

document.getElementById("form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(() => window.forgeSettings.save(input.value), "Saving and restarting FORGE...");
});
clearButton.addEventListener("click", () => run(() => window.forgeSettings.clear(), "Removing the key and restarting FORGE..."));
window.forgeSettings.status().then(show);
