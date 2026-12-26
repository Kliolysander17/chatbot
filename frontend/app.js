"use strict";

const $ = (id) => document.getElementById(id);
const mobile = window.matchMedia("(max-width: 760px)");

let mode = "login";
let currentId = null; // open chat, or null for a new one
let view = 0; // changes when another chat is shown
let busy = false;

// ---------- Server requests ----------

async function api(path, method = "GET", body) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  }).catch(() => {
    throw new Error("Cannot reach the server. Is it still running?");
  });
  if (!response.ok) {
    if (response.status === 401) showAuth();
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "Something went wrong. Try again.");
  }
  return response;
}

function showError(id, message) {
  $(id).textContent = message || "";
  $(id).hidden = !message;
}

// ---------- Log in and sign up ----------

function setMode(next) {
  mode = next;
  const label = mode === "login" ? "Log in" : "Create account";
  $("auth-submit").textContent = label;
  $("password").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("tab-login").classList.toggle("active", mode === "login");
  $("tab-signup").classList.toggle("active", mode === "signup");
  showError("auth-error", "");
}

function showAuth() {
  $("app").hidden = true;
  $("menu").hidden = true;
  $("auth").hidden = false;
  $("messages").replaceChildren();
  $("chat-list").replaceChildren();
}

async function showApp(user) {
  $("auth").hidden = true;
  $("app").hidden = false;
  $("app").classList.toggle("collapsed", mobile.matches);
  $("account-name").textContent = user.username;
  $("avatar").textContent = user.username[0].toUpperCase();
  $("greeting").textContent = `What would you like to ask, ${user.username}?`;
  newChat();
  await loadChats();
}

$("tab-login").onclick = () => setMode("login");
$("tab-signup").onclick = () => setMode("signup");

$("auth-form").onsubmit = async (event) => {
  event.preventDefault();
  showError("auth-error", "");
  $("auth-submit").disabled = true;
  try {
    const response = await api(mode === "login" ? "/api/login" : "/api/register", "POST", {
      username: $("username").value,
      password: $("password").value,
    });
    const user = await response.json();
    $("auth-form").reset();
    await showApp(user);
  } catch (error) {
    showError("auth-error", error.message);
  } finally {
    $("auth-submit").disabled = false;
  }
};

// ---------- Chat list and menus ----------

async function loadChats() {
  const chats = await (await api("/api/conversations")).json();
  $("chat-list").replaceChildren(...chats.map(chatRow));
}

function chatRow(chat) {
  const row = document.createElement("li");
  row.className = "chat-row" + (chat.id === currentId ? " active" : "");
  row.dataset.id = chat.id;

  const title = document.createElement("button");
  title.className = "chat-title";
  title.textContent = chat.title;
  title.title = chat.title;
  title.onclick = () => openChat(chat.id);

  const more = document.createElement("button");
  more.className = "icon-button";
  more.setAttribute("aria-label", `Options for ${chat.title}`);
  more.innerHTML = '<svg class="icon"><use href="#i-dots"/></svg>';
  more.onclick = (event) => {
    event.stopPropagation();
    showMenu(more, [
      { label: "Rename", run: () => renameChat(chat) },
      { label: "Delete", danger: true, run: () => deleteChat(chat) },
    ]);
  };

  row.append(title, more);
  return row;
}

function markActive() {
  for (const row of $("chat-list").children) {
    row.classList.toggle("active", Number(row.dataset.id) === currentId);
  }
}

function showMenu(anchor, items) {
  const menu = $("menu");
  menu.replaceChildren(
    ...items.map(({ label, run, danger }) => {
      const button = document.createElement("button");
      button.textContent = label;
      if (danger) button.className = "danger";
      button.onclick = () => {
        menu.hidden = true;
        run();
      };
      return button;
    }),
  );
  menu.hidden = false;
  // Open below the button, or above it near the bottom of the screen.
  const box = anchor.getBoundingClientRect();
  const below = box.bottom + menu.offsetHeight < window.innerHeight;
  menu.style.top = `${below ? box.bottom + 4 : box.top - menu.offsetHeight - 4}px`;
  menu.style.left = `${Math.max(8, box.right - menu.offsetWidth)}px`;
  menu.firstChild.focus();
}

document.addEventListener("click", (event) => {
  if (!$("menu").contains(event.target)) $("menu").hidden = true;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") $("menu").hidden = true;
});

// Resolves to the typed text (or true) when confirmed, and null when cancelled.
function ask({ title, text = "", value, ok }) {
  const dialog = $("dialog");
  const input = $("dialog-input");
  $("dialog-title").textContent = title;
  $("dialog-text").textContent = text;
  $("dialog-ok").textContent = ok;
  input.hidden = value === undefined;
  input.value = value ?? "";
  dialog.returnValue = "";
  dialog.showModal();
  if (value !== undefined) input.select();
  return new Promise((resolve) => {
    dialog.addEventListener(
      "close",
      () => resolve(dialog.returnValue !== "ok" ? null : value === undefined ? true : input.value),
      { once: true },
    );
  });
}

async function renameChat(chat) {
  const title = await ask({ title: "Rename chat", value: chat.title, ok: "Save" });
  if (title === null) return;
  try {
    await api(`/api/conversations/${chat.id}`, "PATCH", { title });
    await loadChats();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

async function deleteChat(chat) {
  const confirmed = await ask({
    title: "Delete chat?",
    text: `"${chat.title}" will be permanently deleted.`,
    ok: "Delete",
  });
  if (!confirmed) return;
  try {
    await api(`/api/conversations/${chat.id}`, "DELETE");
    if (chat.id === currentId) newChat();
    await loadChats();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

// ---------- Messages ----------

function renderAnswer(element, markdown) {
  element.innerHTML = DOMPurify.sanitize(marked.parse(markdown), {
    FORBID_TAGS: ["img", "style", "form", "input", "button"],
    FORBID_ATTR: ["style", "class", "id"],
  });
  for (const link of element.querySelectorAll("a")) {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
}

function addMessage(role, content) {
  const element = document.createElement("div");
  element.className = role === "user" ? "question" : "answer";
  if (role === "user") element.textContent = content;
  else renderAnswer(element, content);
  $("messages").append(element);
  return element;
}

function scrollToBottom() {
  $("scroller").scrollTop = $("scroller").scrollHeight;
}

function newChat() {
  view += 1;
  currentId = null;
  $("messages").replaceChildren();
  $("welcome").hidden = false;
  showError("chat-error", "");
  markActive();
}

async function openChat(id) {
  const thisView = ++view;
  showError("chat-error", "");
  if (mobile.matches) $("app").classList.add("collapsed");
  try {
    const messages = await (await api(`/api/conversations/${id}/messages`)).json();
    if (thisView !== view) return;
    currentId = id;
    $("welcome").hidden = true;
    $("messages").replaceChildren();
    for (const message of messages) addMessage(message.role, message.content);
    markActive();
    scrollToBottom();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

// Calls onEvent for every line of JSON the server streams.
async function readEvents(response, onEvent) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    const lines = (buffer + value).split("\n");
    buffer = lines.pop();
    for (const line of lines) if (line) onEvent(JSON.parse(line));
  }
}

async function send() {
  const text = $("prompt").value.trim();
  if (busy) return;
  if (!text) {
    showError("chat-error", "Your question is empty. Type something first.");
    return;
  }

  busy = true;
  $("send").disabled = true;
  showError("chat-error", "");
  const thisView = view;
  $("welcome").hidden = true;
  const question = addMessage("user", text);
  const answer = addMessage("assistant", "Thinking...");
  answer.classList.add("waiting");
  $("prompt").value = "";
  resizePrompt();
  scrollToBottom();

  let reply = "";
  let savedId = null;
  try {
    const response = await api("/api/chat", "POST", { message: text, conversation_id: currentId });
    await readEvents(response, (event) => {
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "done") savedId = event.conversation_id;
      if (event.type === "chunk") {
        reply += event.text;
        answer.classList.remove("waiting");
        renderAnswer(answer, reply);
        scrollToBottom();
      }
    });
    if (savedId === null) throw new Error("The connection was cut off. Try again.");
    if (thisView === view) currentId = savedId;
    await loadChats();
  } catch (error) {
    if (thisView === view) {
      // Nothing was saved, so put the question back for another try.
      question.remove();
      answer.remove();
      $("welcome").hidden = $("messages").childElementCount > 0;
      $("prompt").value = text;
      resizePrompt();
      showError("chat-error", error.message);
    }
  } finally {
    busy = false;
    $("send").disabled = false;
  }
}

function resizePrompt() {
  const prompt = $("prompt");
  prompt.style.height = "auto";
  prompt.style.height = `${prompt.scrollHeight}px`;
}

$("composer").onsubmit = (event) => {
  event.preventDefault();
  send();
};
$("prompt").oninput = resizePrompt;
$("prompt").onkeydown = (event) => {
  // Enter sends, Shift+Enter adds a new line.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    send();
  }
};

for (const starter of document.querySelectorAll(".starter")) {
  starter.onclick = () => {
    $("prompt").value = starter.textContent + ": ";
    $("prompt").focus();
    resizePrompt();
  };
}

// ---------- Sidebar and account ----------

$("new-chat").onclick = () => {
  newChat();
  if (mobile.matches) $("app").classList.add("collapsed");
  $("prompt").focus();
};
$("close-sidebar").onclick = () => $("app").classList.add("collapsed");
$("open-sidebar").onclick = (event) => {
  event.stopPropagation();
  $("app").classList.remove("collapsed");
};

$("account-button").onclick = (event) => {
  event.stopPropagation();
  showMenu($("account-button"), [
    {
      label: "Log out",
      run: async () => {
        try {
          await api("/api/logout", "POST");
          showAuth();
        } catch (error) {
          showError("chat-error", error.message);
        }
      },
    },
  ]);
};

// ---------- Start ----------

setMode("login");
api("/api/me")
  .then((response) => response.json())
  .then(showApp)
  .catch(showAuth);
