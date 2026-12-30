"use strict";

const $ = (id) => document.getElementById(id);
const mobile = window.matchMedia("(max-width: 760px)");

let mode = "login";
let currentId = null; // open chat, or null for a new one
let view = 0; // changes when another chat is shown
let projectId = null; // project of what is on screen
let chats = [];
let projects = [];
let quote = ""; // selected answer text the next question is about
let pending = []; // files chosen but not sent yet: {name, size, data}
let busy = false;
let current = null; // the reply being written, kept while other chats are open
let username = "";

// ---------- Address bar: reloading stays on the same page ----------

function setRoute() {
  let hash = "";
  if (currentId !== null) hash = `#chat/${currentId}`;
  else if (projectId !== null) hash = `#project/${projectId}`;
  history.replaceState(null, "", location.pathname + hash);
}

function restore(route) {
  const [, kind, id] = route.match(/^#(chat|project)\/(\d+)$/) ?? [];
  if (kind === "chat" && chats.some((chat) => chat.id === Number(id))) openChat(Number(id));
  if (kind === "project" && projects.some((item) => item.id === Number(id))) openProject(Number(id));
}

// ---------- Greeting ----------

const recentGreetings = [];

function greet() {
  const now = new Date();
  const hour = now.getHours();
  const time = hour < 11 ? "Good morning" : hour < 15 ? "Good afternoon" : hour < 18 ? "Nice to see you this afternoon" : "Good evening";
  const day = now.toLocaleDateString("en-US", { weekday: "long" });
  const name = settings.nickname || username;
  const greetings = [
    `${time}, ${name}.`,
    `What are you curious about, ${name}?`,
    `Ready when you are, ${name}.`,
    "What shall we figure out today?",
    `Got a question, ${name}? Let's hear it.`,
    "Where should we start?",
    `What's on your mind, ${name}?`,
    `Happy ${day}, ${name}.`,
    `${day} is a good day to learn something.`,
    `Back again, ${name}. What's next?`,
    "Ask the question you've been putting off.",
    "Big question or small one?",
    `Pick a topic, ${name}. I'm listening.`,
    "What would you like to understand better?",
    "Stuck on something? Show me.",
    "Let's turn a question into an answer.",
    `What are we working on, ${name}?`,
    "Start anywhere. We can sort it out as we go.",
    `Good to have you here, ${name}.`,
    "Which puzzle is it today?",
    ...(hour < 5 || hour >= 22 ? [`Still up, ${name}?`, "A late-night question? Go ahead."] : []),
    ...(hour >= 5 && hour < 11 ? [`Fresh start, ${name}. What first?`, "Coffee first, or a question?"] : []),
    ...(now.getDay() % 6 === 0 ? [`Weekend project, ${name}?`] : []),
  ].filter((text) => !recentGreetings.includes(text));
  const chosen = greetings[Math.floor(Math.random() * greetings.length)];
  recentGreetings.push(chosen);
  if (recentGreetings.length > 8) recentGreetings.shift();
  $("greeting").textContent = chosen;
  showExamples();
}

// Three boxes, each from a different topic, never the ones shown last time.
const EXAMPLES = [
  [
    "Explain a hard topic in simple words",
    "How does the internet actually work?",
    "Why is the sky blue?",
    "Teach me one science fact with an example",
    "What is inflation, in everyday terms?",
    "How do vaccines protect us?",
  ],
  [
    "Help me plan my study week",
    "Make a simple morning routine",
    "Help me break a big task into small steps",
    "How do I stay focused while studying?",
    "Plan a cheap weekend with friends",
    "Help me prepare for a presentation",
  ],
  [
    "Check the grammar in my writing",
    "Help me write a polite email to a teacher",
    "Make my paragraph shorter and clearer",
    "Give me ideas for a short story",
    "Help me write a self-introduction",
    "Suggest a title for my essay",
  ],
  [
    "Explain what a Python function is",
    "Quiz me with five general knowledge questions",
    "Practice an English conversation with me",
    "Give me a project idea for beginner coders",
    "Suggest an easy dinner recipe",
    "Recommend a new hobby to try",
  ],
];

let shownExamples = [];

function showExamples() {
  const pick = (list) => list[Math.floor(Math.random() * list.length)];
  const topics = [...EXAMPLES].sort(() => Math.random() - 0.5).slice(0, 3);
  shownExamples = topics.map((list) => pick(list.filter((text) => !shownExamples.includes(text))));
  [...$("examples").children].forEach((button, index) => {
    button.textContent = shownExamples[index];
  });
}

// ---------- Server requests ----------

async function api(path, method = "GET", body, signal) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    signal,
  }).catch((error) => {
    if (error.name === "AbortError") throw error;
    throw new Error("Cannot reach the server. Is it still running?");
  });
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/login") showAuth();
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
  $("username-label").textContent = mode === "login" ? "Email or username" : "Username";
  $("username-hint").hidden = mode === "login";
  $("forgot-link").hidden = mode !== "login";
  $("code-field").hidden = true;
  $("login-code").value = "";
  googleStep = false;
  $("password-hint").hidden = mode === "login";
  $("email-field").hidden = mode === "login";
  $("password").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("tab-login").classList.toggle("active", mode === "login");
  $("tab-signup").classList.toggle("active", mode === "signup");
  showError("auth-error", "");
}

function showAuth() {
  if (current) {
    current.dropped = true;
    current.controller.abort();
    current = null;
    busy = false;
  }
  $("manage-dialog").close();
  $("settings-dialog").close();
  $("code-field").hidden = true;
  if (!$("app").hidden) setMode("login"); // after logging out
  $("search").value = "";
  $("chats-heading").textContent = "Chats";
  $("no-results").hidden = true;
  $("project-list").hidden = false;
  document.querySelector(".project-head").hidden = false;
  setQuote("");
  $("search-toggle").setAttribute("aria-pressed", "false");
  pending = [];
  showPending();
  stopReading();
  $("app").hidden = true;
  $("menu").hidden = true;
  $("auth").hidden = false;
  $("messages").replaceChildren();
  $("chat-list").replaceChildren();
  $("project-list").replaceChildren();
  $("project-page").hidden = true;
  chats = [];
  projects = [];
}

async function showApp(user) {
  account = user;
  settings = user.settings;
  username = user.username;
  applySettings();
  $("auth").hidden = true;
  $("app").hidden = false;
  $("app").classList.toggle("collapsed", mobile.matches || settings.sidebar === "closed");
  showAvatar();
  const route = location.hash; // read it before newChat() clears it
  newChat();
  await loadSidebar();
  restore(route);
}

$("tab-login").onclick = () => setMode("login");
$("tab-signup").onclick = () => setMode("signup");

let googleStep = false; // a Google login waiting for an authenticator code

function needCode(result) {
  if (!result.need_code) return false;
  $("code-field").hidden = false;
  $("login-code").focus();
  return true;
}

$("auth-form").onsubmit = async (event) => {
  event.preventDefault();
  showError("auth-error", "");
  $("auth-submit").disabled = true;
  try {
    if (googleStep) {
      await api("/api/auth/google/code", "POST", { code: $("login-code").value });
      googleStep = false;
      $("auth-form").reset();
      await showApp(await (await api("/api/me")).json());
      return;
    }
    const response = await api(mode === "login" ? "/api/login" : "/api/register", "POST", {
      username: $("username").value,
      password: $("password").value,
      email: mode === "signup" ? $("email").value : "",
      code: $("login-code").value,
    });
    if (needCode(await response.json())) return;
    const user = await (await api("/api/me")).json();
    $("auth-form").reset();
    await showApp(user);
  } catch (error) {
    showError("auth-error", error.message);
  } finally {
    $("auth-submit").disabled = false;
  }
};

// ---------- Chat list and menus ----------

async function loadSidebar() {
  [chats, projects] = await Promise.all(
    ["/api/conversations", "/api/projects"].map(async (path) => (await api(path)).json()),
  );
  renderChats();
  if ($("search").value.trim()) await runSearch();
  $("project-list").replaceChildren(...projects.map(projectRow));
  refreshPage();
  markActive();
}

// A sidebar line: a title plus the three-dot button.
function sidebarRow(label, onOpen, menuItems) {
  const row = document.createElement("li");
  row.className = "chat-row";

  const title = document.createElement("button");
  title.className = "chat-title";
  title.textContent = label;
  title.title = label;
  title.onclick = onOpen;

  const more = document.createElement("button");
  more.className = "icon-button";
  more.setAttribute("aria-label", `Options for ${label}`);
  more.innerHTML = '<svg class="icon"><use href="#i-dots"/></svg>';
  more.onclick = (event) => {
    event.stopPropagation();
    showMenu(more, menuItems(more));
  };

  row.append(title, more);
  return row;
}

function isSaved(job, messages) {
  if (job.replaceId) return !messages.some((item) => item.id === job.replaceId);
  return messages.filter((item) => item.role === "user").length > job.before;
}

// A new chat is saved only when its first answer is done. This row leads back to it.
function pendingRow(job) {
  const row = document.createElement("li");
  row.className = "chat-row pending";
  const title = document.createElement("button");
  title.type = "button";
  title.className = "chat-title";
  title.textContent = job.label;
  title.onclick = () => {
    view += 1;
    stopReading();
    currentId = null;
    projectId = job.projectId;
    showError("chat-error", "");
    $("messages").replaceChildren(...job.nodes);
    if (mobile.matches) $("app").classList.add("collapsed");
    setRoute();
    refreshPage();
    markActive();
    scrollToBottom();
  };
  row.append(title);
  return row;
}

function renderChats() {
  const rows = chats.map(chatRow);
  if (current && current.chatId === null) rows.unshift(pendingRow(current));
  $("chat-list").replaceChildren(...rows);
}

function chatRow(chat) {
  const row = sidebarRow(chat.title, () => openChat(chat.id), (anchor) => {
    const items = [
      { label: "Rename", run: () => renameChat(chat) },
      { label: "Add to project", run: () => chooseProject(anchor, chat) },
    ];
    if (chat.project_id !== null) {
      items.push({ label: "Remove from project", run: () => moveChat(chat, null) });
    }
    items.push({ label: "Delete", danger: true, run: () => deleteChat(chat) });
    return items;
  });
  row.dataset.id = chat.id;
  return row;
}

function projectRow(project) {
  const row = sidebarRow(project.name, () => openProject(project.id), () => [
    { label: "Edit", run: () => editProject(project) },
    { label: "Delete", danger: true, run: () => deleteProject(project) },
  ]);
  row.dataset.id = project.id;
  return row;
}

function markActive() {
  for (const row of $("chat-list").children) {
    const active = row.classList.contains("pending")
      ? viewingReply()
      : Number(row.dataset.id) === currentId;
    row.classList.toggle("active", active);
  }
  for (const row of $("project-list").children) {
    row.classList.toggle("active", currentId === null && Number(row.dataset.id) === projectId);
  }
}

function showMenu(anchor, items) {
  const menu = $("menu");
  menu.replaceChildren(
    ...items.map(({ label, run, danger }) => {
      const button = document.createElement("button");
      button.textContent = label;
      if (danger) button.className = "danger";
      button.onclick = (event) => {
        event.stopPropagation(); // run() may open a second menu
        menu.hidden = true;
        run();
      };
      return button;
    }),
  );
  menu.hidden = false;
  // From the sidebar the menu opens beside it, so it does not cover the chat list.
  const box = anchor.getBoundingClientRect();
  const sidebar = anchor.closest(".sidebar")?.getBoundingClientRect();
  const beside = sidebar && !mobile.matches;
  const gap = 10;
  let top = beside ? box.top - 4 : box.bottom + gap;
  if (top + menu.offsetHeight > window.innerHeight - 8) {
    top = beside ? window.innerHeight - menu.offsetHeight - 8 : box.top - menu.offsetHeight - gap;
  }
  menu.style.top = `${Math.max(8, top)}px`;
  menu.style.left = `${beside ? sidebar.right + gap : Math.max(8, box.right - menu.offsetWidth)}px`;
  menu.firstChild.focus();
}

document.addEventListener("click", (event) => {
  if (!$("menu").contains(event.target)) $("menu").hidden = true;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") $("menu").hidden = true;
});

// Resolves to the typed text (or true) when confirmed, and null when cancelled.
function ask({ title, text = "", value, ok, secret = false }) {
  const dialog = $("dialog");
  const input = $("dialog-input");
  $("dialog-title").textContent = title;
  $("dialog-text").textContent = text;
  $("dialog-ok").textContent = ok;
  input.hidden = value === undefined;
  input.type = secret ? "password" : "text";
  input.value = value ?? "";
  input.maxLength = { "What was wrong?": 300, "Authenticator code": 12 }[title] ?? (secret ? 200 : 60);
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
    await loadSidebar();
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
    if (chat.id === currentId) newChat(projectId);
    await loadSidebar();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

// ---------- Projects ----------

// Shows the right header for what is on screen: welcome, project page, or chat.
function refreshPage() {
  updateSendButton();
  const project = projects.find((item) => item.id === projectId);
  const empty = $("messages").childElementCount === 0;
  $("welcome").hidden = !empty || Boolean(project);
  $("project-page").hidden = !empty || !project;
  $("crumb").hidden = empty || !project;
  const chat = chats.find((item) => item.id === currentId);
  $("top-title").textContent = chat?.title ?? project?.name ?? "";
  if (!project) return;

  $("crumb").textContent = project.name;
  $("project-title").textContent = project.name;
  $("project-instructions").textContent = project.instructions || "No instructions yet.";
  $("project-files").replaceChildren(
    ...project.files.map((file) => {
      const item = document.createElement("li");
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "\u00d7";
      remove.setAttribute("aria-label", `Remove ${file.name}`);
      remove.onclick = () => removeProjectFile(project, file);
      item.append(file.name, remove);
      return item;
    }),
  );
  const inside = chats.filter((chat) => chat.project_id === project.id);
  $("project-empty").hidden = inside.length > 0;
  $("project-chats").replaceChildren(
    ...inside.map((chat) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.textContent = chat.title;
      button.onclick = () => openChat(chat.id);
      item.append(button);
      return item;
    }),
  );
}

function openProject(id) {
  newChat(id);
  if (mobile.matches) $("app").classList.add("collapsed");
}

async function removeProjectFile(project, file) {
  const confirmed = await ask({
    title: "Remove file?",
    text: `"${file.name}" will be removed from this project.`,
    ok: "Remove",
  });
  if (!confirmed) return;
  try {
    await api(`/api/projects/${project.id}/files/${file.id}`, "DELETE");
    await loadSidebar();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

$("add-project-file").onclick = () => $("project-file-input").click();
$("project-file-input").onchange = async () => {
  const file = $("project-file-input").files[0];
  const target = projectId;
  $("project-file-input").value = "";
  if (!file) return;
  showError("chat-error", "");
  if (file.size > MAX_FILE_BYTES) {
    showError("chat-error", `${file.name} is larger than 5 MB.`);
    return;
  }
  try {
    await api(`/api/projects/${target}/files`, "POST", await readFile(file));
    await loadSidebar();
  } catch (error) {
    showError("chat-error", error.message);
  }
};

// Resolves to the saved project, or null when cancelled.
function projectForm(project) {
  const dialog = $("project-dialog");
  $("project-dialog-title").textContent = project ? "Edit project" : "New project";
  $("project-name").value = project?.name ?? "";
  $("project-rules").value = project?.instructions ?? "";
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener(
      "close",
      async () => {
        if (dialog.returnValue !== "ok") return resolve(null);
        try {
          const response = await api(
            project ? `/api/projects/${project.id}` : "/api/projects",
            project ? "PATCH" : "POST",
            { name: $("project-name").value, instructions: $("project-rules").value },
          );
          const saved = await response.json();
          await loadSidebar();
          resolve(saved);
        } catch (error) {
          showError("chat-error", error.message);
          resolve(null);
        }
      },
      { once: true },
    );
  });
}

async function editProject(project) {
  await projectForm(project);
}

async function deleteProject(project) {
  const confirmed = await ask({
    title: "Delete project?",
    text: `"${project.name}" will be deleted. Its chats are kept.`,
    ok: "Delete",
  });
  if (!confirmed) return;
  try {
    await api(`/api/projects/${project.id}`, "DELETE");
    if (project.id === projectId) {
      if (currentId === null) newChat();
      else projectId = null;
    }
    await loadSidebar();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

function chooseProject(anchor, chat) {
  const items = projects
    .filter((project) => project.id !== chat.project_id)
    .map((project) => ({ label: project.name, run: () => moveChat(chat, project.id) }));
  items.push({
    label: "New project...",
    run: async () => {
      const project = await projectForm();
      if (project) await moveChat(chat, project.id);
    },
  });
  showMenu(anchor, items);
}

async function moveChat(chat, target) {
  try {
    await api(`/api/conversations/${chat.id}`, "PATCH", { project_id: target });
    if (chat.id === currentId) projectId = target;
    await loadSidebar();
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
  for (const block of element.querySelectorAll("pre")) {
    const box = document.createElement("div");
    box.className = "code";
    const copy = actionButton("copy", "Copy code", (button) => copyText(block.textContent, button));
    block.replaceWith(box);
    box.append(block, copy);
  }
}

// A question may start with "> quoted text", shown as a separate block.
function renderQuestion(element, content) {
  element.dataset.raw = content;
  const [, quoted, text] = content.match(/^> (.*)\n\n([\s\S]*)$/) ?? [];
  if (quoted === undefined) {
    element.textContent = content;
    return;
  }
  const block = document.createElement("span");
  block.className = "quoted";
  block.textContent = quoted;
  element.replaceChildren(block, text);
}

function addMessage(role, content) {
  const element = document.createElement("div");
  element.className = role === "user" ? "question" : "answer";
  if (role === "user") renderQuestion(element, content);
  else renderAnswer(element, content);
  $("messages").append(element);
  return element;
}

// ---------- Files ----------

const MAX_FILES = 3;
const MAX_FILE_BYTES = 5 * 1024 * 1024;

// Saved files have an id and get a link. Unsaved ones only show their name.
function fileList(files) {
  const list = document.createElement("ul");
  list.className = "files";
  list.append(...files.map((file) => {
    const item = document.createElement("li");
    if (file.id === undefined) {
      item.textContent = file.name;
      return item;
    }
    const link = document.createElement("a");
    link.href = `/api/attachments/${file.id}`;
    link.target = "_blank";
    if (file.mime_type.startsWith("image/")) {
      const image = document.createElement("img");
      image.src = link.href;
      image.alt = file.name;
      link.append(image);
    } else {
      link.textContent = file.name;
    }
    item.append(link);
    return item;
  }));
  return list;
}

function showPending() {
  $("pending").replaceChildren(
    ...pending.map((file, index) => {
      const item = document.createElement("li");
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "\u00d7";
      remove.setAttribute("aria-label", `Remove ${file.name}`);
      remove.onclick = () => {
        pending.splice(index, 1);
        showPending();
      };
      item.append(file.name, remove);
      return item;
    }),
  );
}

function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    // The result looks like "data:<type>;base64,<data>".
    reader.onload = () =>
      resolve({ name: file.name, data: reader.result.slice(reader.result.indexOf(",") + 1) });
    reader.onerror = () => reject(new Error(`${file.name} could not be read.`));
    reader.readAsDataURL(file);
  });
}

async function addFiles(files) {
  showError("chat-error", "");
  for (const file of files) {
    if (pending.length >= MAX_FILES) {
      showError("chat-error", `Attach at most ${MAX_FILES} files at a time.`);
      break;
    }
    if (file.size > MAX_FILE_BYTES) {
      showError("chat-error", `${file.name} is larger than 5 MB.`);
      continue;
    }
    try {
      pending.push(await readFile(file));
    } catch (error) {
      showError("chat-error", error.message);
    }
  }
  showPending();
}

$("attach").onclick = () => $("file-input").click();
$("file-input").onchange = async () => {
  await addFiles([...$("file-input").files]);
  $("file-input").value = ""; // allows choosing the same file again
};

// ---------- Buttons under an answer ----------

function setIcon(button, icon) {
  button.innerHTML = `<svg class="icon"><use href="#i-${icon}"/></svg>`;
}

function actionButton(icon, label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button";
  button.title = label;
  button.setAttribute("aria-label", label);
  setIcon(button, icon);
  button.onclick = (event) => {
    event.stopPropagation();
    onClick(button);
  };
  return button;
}

// Sources and Google's search suggestions under an answer that used web search.
function addSources(answer, message) {
  const extras = [];
  const links = (message.sources ?? []).filter((source) => /^https?:\/\//.test(source.url));
  if (links.length) {
    const list = document.createElement("ul");
    list.className = "sources";
    list.setAttribute("aria-label", "Sources");
    list.append(...links.map((source) => {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = source.url;
      link.textContent = source.title;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
      return item;
    }));
    extras.push(list);
  }
  if (message.has_suggestions) {
    const frame = document.createElement("iframe");
    frame.className = "suggestions";
    frame.title = "Google Search suggestions";
    frame.setAttribute("sandbox", "allow-popups allow-popups-to-escape-sandbox");
    frame.src = `/api/messages/${message.id}/suggestions`;
    extras.push(frame);
  }
  answer.after(...extras);
  return extras.at(-1) ?? answer;
}

// message is a saved answer: {id, content, feedback, sources, has_suggestions}.
function addActions(answer, message) {
  const question = answer.previousElementSibling?.dataset.raw ?? "";
  const row = document.createElement("div");
  row.className = "actions";

  let rating = message.feedback;
  const thumbs = [
    [1, "up", "Good answer"],
    [-1, "down", "Bad answer"],
  ].map(([value, icon, label]) => {
    const button = actionButton(icon, label, async () => {
      const next = rating === value ? null : value;
      try {
        await api(`/api/messages/${message.id}/feedback`, "PUT", { value: next });
        rating = next;
        showRating();
        if (next === -1) {
          const note = await ask({
            title: "What was wrong?",
            text: "Optional. Stod uses this to adjust its next answers for you.",
            value: "",
            ok: "Send",
          });
          if (note) {
            await api(`/api/messages/${message.id}/feedback`, "PUT", { value: -1, note });
          }
        }
      } catch (error) {
        showError("chat-error", error.message);
      }
    });
    button.dataset.value = value;
    return button;
  });
  const showRating = () => {
    for (const button of thumbs) {
      button.setAttribute("aria-pressed", Number(button.dataset.value) === rating);
    }
  };
  showRating();

  row.append(
    actionButton("copy", "Copy", (button) => copyText(message.content, button)),
    ...thumbs,
    actionButton("speak", "Read aloud", (button) => readAloud(answer.textContent, button)),
    actionButton("share", "Share", (button) => share(button, question, message.content)),
  );
  const redo = actionButton("redo", "Regenerate", () => {
    const asked = questionBefore(answer);
    if (asked?.dataset.id) send({ replaceFrom: asked, text: asked.dataset.raw });
  });
  redo.classList.add("regenerate");
  row.append(redo);
  addSources(answer, message).after(row);
}

async function copyText(text, button) {
  try {
    await navigator.clipboard.writeText(text);
    setIcon(button, "check");
    setTimeout(() => setIcon(button, "copy"), 1500);
  } catch {
    showError("chat-error", "Could not copy. Select the text and copy it yourself.");
  }
}

let speaking = null; // the button that is reading now

function stopReading() {
  window.speechSynthesis?.cancel();
  if (speaking && speaking.id !== "voice-test") setIcon(speaking, "speak");
  speaking = null;
}

function readAloud(text, button, label) {
  if (!window.speechSynthesis) {
    showError("chat-error", "This browser cannot read text aloud.");
    return;
  }
  const wasThis = speaking === button;
  stopReading();
  if (wasThis) return;

  // A rough guess between Indonesian and English to pick the voice.
  const indonesian = (text.match(/\b(yang|dan|di|ini|itu|untuk|dengan|kamu)\b/gi) || []).length > 2;
  // Some browsers cut off long speech, so read one sentence at a time.
  const sentences = text.match(/[^.!?\n]+[.!?]*/g)?.filter((part) => part.trim()) ?? [];
  if (!sentences.length) return;
  speaking = button;
  if (!label) setIcon(button, "stop");
  sentences.forEach((sentence, index) => {
    const speech = new SpeechSynthesisUtterance(sentence);
    speech.lang = indonesian ? "id-ID" : "en-US";
    speech.rate = settings.rate ?? 1;
    const voice = window.speechSynthesis.getVoices().find((item) => item.name === settings.voice);
    if (voice) Object.assign(speech, { voice, lang: voice.lang });
    if (index === sentences.length - 1) {
      speech.onend = () => {
        if (speaking === button) stopReading();
      };
    }
    window.speechSynthesis.speak(speech);
  });
}

function share(button, question, answer) {
  const text = `Question:\n${question}\n\nAnswer:\n${answer}\n`;
  const items = [
    { label: "Copy question and answer", run: () => copyText(text, button) },
    { label: "Download as file", run: () => download(text) },
  ];
  if (navigator.share) {
    items.push({ label: "Send to an app...", run: () => navigator.share({ text }).catch(() => {}) });
  }
  showMenu(button, items);
}

function download(text) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  link.download = "answer.md";
  link.click();
  URL.revokeObjectURL(link.href);
}

function questionBefore(element) {
  while (element && !element.classList.contains("question")) element = element.previousElementSibling;
  return element;
}

// Gives a saved question its edit button.
function addEdit(question, id) {
  question.dataset.id = id;
  const edit = actionButton("pencil", "Edit question", () => editQuestion(question));
  edit.classList.add("edit-question");
  question.append(edit);
}

function editQuestion(question) {
  if (busy || question.querySelector("textarea")) return;
  const raw = question.dataset.raw;
  const [, quoted, text] = raw.match(/^> (.*)\n\n([\s\S]*)$/) ?? [null, undefined, raw];
  const saved = [...question.childNodes];
  const input = document.createElement("textarea");
  input.value = text;
  input.rows = 3;
  input.maxLength = { "What was wrong?": 300, "Authenticator code": 12 }[title] ?? (secret ? 200 : 60);
  input.setAttribute("aria-label", "Edit your question");
  const note = document.createElement("small");
  note.textContent = "Messages after this one will be replaced.";
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "chip-button";
  cancel.textContent = "Cancel";
  cancel.onclick = () => question.replaceChildren(...saved);
  const save = document.createElement("button");
  save.type = "button";
  save.className = "button primary";
  save.textContent = "Send";
  save.onclick = () => {
    const changed = input.value.trim();
    if (!changed) return;
    question.replaceChildren(...saved);
    send({ replaceFrom: question, text: quoted ? `> ${quoted}\n\n${changed}` : changed });
  };
  const bar = document.createElement("span");
  bar.className = "edit-bar";
  bar.append(note, cancel, save);
  question.replaceChildren(input, bar);
  input.focus();
}

// Follow new text only when the reader is already at the bottom.
function nearBottom() {
  const scroller = $("scroller");
  return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
}

function scrollToBottom() {
  $("scroller").scrollTop = $("scroller").scrollHeight;
}

function newChat(project = null) {
  stopReading();
  view += 1;
  currentId = null;
  projectId = project;
  $("messages").replaceChildren();
  showError("chat-error", "");
  setQuote("");
  $("search-toggle").setAttribute("aria-pressed", Boolean(settings.web_search));
  greet();
  refreshPage();
  markActive();
  setRoute();
}

async function openChat(id) {
  const thisView = ++view;
  stopReading();
  showError("chat-error", "");
  if (mobile.matches) $("app").classList.add("collapsed");
  try {
    const messages = await (await api(`/api/conversations/${id}/messages`)).json();
    if (thisView !== view) return;
    currentId = id;
    projectId = chats.find((chat) => chat.id === id)?.project_id ?? null;
    $("messages").replaceChildren();
    setQuote("");
    setRoute();
    // An answer still being written is not saved yet, so add it back by hand.
    const live = current?.chatId === id && !isSaved(current, messages) ? current : null;
    const cut = live?.replaceId ? messages.findIndex((item) => item.id === live.replaceId) : -1;
    for (const message of cut < 0 ? messages : messages.slice(0, cut)) {
      if (message.files.length) $("messages").append(fileList(message.files));
      const element = addMessage(message.role, message.content);
      if (message.role === "assistant") addActions(element, message);
      else addEdit(element, message.id);
    }
    if (live) $("messages").append(...live.nodes);
    refreshPage();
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

// True when the answer being written is on screen.
function viewingReply() {
  return Boolean(current?.nodes.at(-1).isConnected);
}

function updateSendButton() {
  const stop = viewingReply();
  if ($("send").classList.contains("stop") === stop) return;
  $("send").classList.toggle("stop", stop);
  $("send").setAttribute("aria-label", stop ? "Stop" : "Send");
  setIcon($("send"), stop ? "stop" : "send");
}

function setBusy(value) {
  busy = value;
  $("messages").classList.toggle("busy", value);
  updateSendButton();
}

async function stopReply() {
  if (!current) return;
  if (!current.started) {
    current.controller.abort(); // nothing written yet: give the question back
    return;
  }
  try {
    await api("/api/chat/stop", "POST", { request_id: current.id });
  } catch (error) {
    showError("chat-error", error.message);
  }
}

// With replaceFrom, an earlier question is asked again and what followed it is replaced.
async function send({ replaceFrom = null, text = null } = {}) {
  if (busy) return;
  const fromBox = replaceFrom === null;
  const typed = fromBox ? $("prompt").value.trim() : text;
  if (fromBox && !typed && !pending.length) {
    showError("chat-error", "Your question is empty. Type something first.");
    return;
  }
  if (fromBox && quote && !typed) {
    showError("chat-error", "Type your question about the selected text.");
    return;
  }

  setBusy(true);
  showError("chat-error", "");
  stopReading();
  const quoted = fromBox ? quote : "";
  const message = quoted ? `> ${quoted}\n\n${typed}` : typed;
  const files = fromBox ? pending : [];
  const removed = []; // messages being replaced, to restore if the request fails
  if (fromBox) {
    setQuote("");
    pending = [];
    showPending();
    $("prompt").value = "";
    resizePrompt();
  } else {
    let first = replaceFrom;
    if (first.previousElementSibling?.classList.contains("files")) first = first.previousElementSibling;
    while (first) {
      removed.push(first);
      first = first.nextElementSibling;
    }
    for (const element of removed) element.remove();
  }
  // Editing keeps the files that were attached to the question.
  const kept = removed[0]?.classList.contains("files") ? removed[0].cloneNode(true) : null;
  const attached = kept ?? fileList(files);
  $("messages").append(attached);
  const question = addMessage("user", message || "Please look at the attached file.");
  const answer = addMessage("assistant", "Thinking...");
  answer.classList.add("waiting");
  const label = (typed || "New chat").replace(/\s+/g, " ").slice(0, 60);
  const job = {
    id: crypto.randomUUID(),
    controller: new AbortController(),
    started: false,
    chatId: currentId,
    projectId,
    label,
    nodes: [attached, question, answer],
    replaceId: fromBox ? null : Number(replaceFrom.dataset.id),
    before: $("messages").querySelectorAll(".question").length - 1,
  };
  current = job;
  updateSendButton();
  if (job.chatId === null) renderChats();
  markActive();
  refreshPage();
  scrollToBottom();

  let reply = "";
  let done = null;
  try {
    const response = await api("/api/chat", "POST", {
      message,
      conversation_id: currentId,
      project_id: projectId,
      files,
      web_search: searching(),
      replace_from: job.replaceId,
      request_id: job.id,
    }, job.controller.signal);
    await readEvents(response, (event) => {
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "done") done = event;
      if (event.type === "chunk") {
        const follow = answer.isConnected && nearBottom();
        reply += event.text;
        job.started = true;
        answer.classList.remove("waiting");
        renderAnswer(answer, reply);
        if (follow && settings.auto_scroll) scrollToBottom();
      }
    });
    if (!done) throw new Error("The connection was cut off. Try again.");
    if (job.dropped) return; // logged out meanwhile
    current = null;
    if (answer.isConnected) {
      const follow = nearBottom();
      currentId = done.conversation_id;
      setRoute();
      attached.replaceChildren(...fileList(done.files).children);
      addEdit(question, done.question_id);
      addActions(answer, {
        id: done.message_id,
        content: reply,
        feedback: null,
        sources: done.sources,
        has_suggestions: done.has_suggestions,
      });
      if (follow && settings.auto_scroll) scrollToBottom();
    }
    await loadSidebar();
  } catch (error) {
    if (job.dropped) return;
    current = null;
    const visible = answer.isConnected;
    // Nothing was saved, so put everything back as it was.
    attached.remove();
    question.remove();
    answer.remove();
    if (visible) $("messages").append(...removed);
    if (fromBox && (visible || (!$("prompt").value && !pending.length))) {
      pending = files;
      setQuote(quoted);
      showPending();
      $("prompt").value = typed;
      resizePrompt();
    }
    renderChats();
    refreshPage();
    markActive();
    if (error.name !== "AbortError") {
      const where = visible ? "" : "Your question in another chat was not answered. ";
      showError("chat-error", where + error.message);
    }
  } finally {
    current = null;
    setBusy(false);
  }
}

function searching() {
  return !$("search-toggle").hidden && $("search-toggle").getAttribute("aria-pressed") === "true";
}

$("search-toggle").onclick = () => {
  $("search-toggle").setAttribute("aria-pressed", !searching());
};

function resizePrompt() {
  const prompt = $("prompt");
  prompt.style.height = "auto";
  prompt.style.height = `${prompt.scrollHeight}px`;
}

$("composer").onsubmit = (event) => {
  event.preventDefault();
  if (viewingReply()) stopReply();
  else if (busy) showError("chat-error", "Stod is still answering in another chat. Wait for it to finish.");
  else send();
};
$("prompt").oninput = resizePrompt;
$("prompt").onkeydown = (event) => {
  // Enter sends and Shift+Enter adds a line, unless the user chose Ctrl+Enter to send.
  const sends = settings.enter_sends ? !event.shiftKey : event.ctrlKey || event.metaKey;
  if (event.key === "Enter" && sends && !event.isComposing) {
    event.preventDefault();
    if (!viewingReply()) $("composer").requestSubmit(); // Enter never stops an answer
  }
};

// ---------- Ask about selected text ----------

function setQuote(text) {
  quote = text;
  $("quote-text").textContent = text;
  $("quote-chip").hidden = !text;
  $("quote-button").hidden = true;
}

// Shows the button when text inside one answer is selected.
function checkSelection() {
  const selection = window.getSelection();
  const answerOf = (node) => (node?.nodeType === 1 ? node : node?.parentElement)?.closest(".answer");
  const answer = answerOf(selection.anchorNode);
  const text = selection.toString().replace(/\s+/g, " ").trim();
  const button = $("quote-button");
  if (!text || !answer || answer !== answerOf(selection.focusNode)) {
    button.hidden = true;
    return;
  }
  const box = selection.getRangeAt(0).getBoundingClientRect();
  button.hidden = false;
  button.dataset.text = text.slice(0, 1000);
  button.style.top = `${Math.min(box.bottom + 8, window.innerHeight - 48)}px`;
  button.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - 160))}px`;
}

document.addEventListener("selectionchange", checkSelection);
$("scroller").addEventListener("scroll", () => ($("quote-button").hidden = true));
$("quote-button").onmousedown = (event) => event.preventDefault(); // keep the selection
$("quote-button").onclick = () => {
  setQuote($("quote-button").dataset.text);
  window.getSelection().removeAllRanges();
  $("prompt").focus();
};
$("quote-remove").onclick = () => setQuote("");

// ---------- Search ----------

let searchTimer;

async function runSearch() {
  const query = $("search").value.trim();
  try {
    const found = query
      ? await (await api(`/api/search?q=${encodeURIComponent(query)}`)).json()
      : chats;
    if (query !== $("search").value.trim()) return; // the user typed more meanwhile
    $("chat-list").replaceChildren(...found.map(chatRow));
    $("chats-heading").textContent = query ? "Results" : "Chats";
    $("no-results").hidden = !query || found.length > 0;
    for (const element of [document.querySelector(".project-head"), $("project-list")]) {
      element.hidden = Boolean(query);
    }
    markActive();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

$("search").oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(runSearch, 250);
};

// ---------- Sidebar and account ----------

$("new-project").onclick = async () => {
  const project = await projectForm();
  if (project) openProject(project.id);
};
$("edit-project").onclick = () => editProject(projects.find((item) => item.id === projectId));
$("crumb").onclick = () => openProject(projectId);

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
    { label: "Settings", run: () => openSettings() },
    { label: "Log out", run: logOut },
  ]);
};

async function logOut() {
  try {
    await api("/api/logout", "POST");
    history.replaceState(null, "", location.pathname);
    showAuth();
  } catch (error) {
    showError("chat-error", error.message);
  }
}

function showThemeIcon() {
  const dark = document.documentElement.dataset.theme === "dark";
  initSettings();

for (const button of document.querySelectorAll(".theme-toggle")) {
    setIcon(button, dark ? "sun" : "moon");
    button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
  }
}

// ---------- All chats overlay ----------

let selecting = false;

const checkedIds = () =>
  [...$("manage-list").querySelectorAll("input:checked")].map((box) => Number(box.value));

const shownChats = () => {
  const query = $("manage-search").value.trim().toLowerCase();
  return chats.filter((chat) => chat.title.toLowerCase().includes(query));
};

function updateSelection() {
  const count = checkedIds().length;
  $("delete-selected").disabled = count === 0;
  $("delete-selected").textContent = count ? `Delete ${count}` : "Delete";
  $("select-all").checked = count > 0 && count === $("manage-list").children.length;
  $("manage-count").textContent = selecting
    ? `${count} selected`
    : `${chats.length} ${chats.length === 1 ? "chat" : "chats"}`;
}

function fillManageList() {
  const shown = shownChats();
  $("manage-empty").hidden = shown.length > 0;
  $("manage-dialog").classList.toggle("selecting", selecting);
  $("select-mode").textContent = selecting ? "Cancel" : "Select";
  $("manage-list").replaceChildren(
    ...shown.map((chat) => {
      const item = document.createElement("li");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = chat.id;
      box.className = "selecting-only";
      box.setAttribute("aria-label", `Select ${chat.title}`);
      box.onchange = updateSelection;
      const title = document.createElement("button");
      title.type = "button";
      title.textContent = chat.title;
      title.onclick = () => {
        if (selecting) {
          box.checked = !box.checked;
          updateSelection();
          return;
        }
        $("manage-dialog").close();
        openChat(chat.id);
      };
      item.append(box, title);
      return item;
    }),
  );
  updateSelection();
}

function openManage() {
  selecting = false;
  $("manage-search").value = "";
  fillManageList();
  $("manage-dialog").showModal();
}

$("manage-close").onclick = () => $("manage-dialog").close();
$("manage-new").onclick = () => {
  $("manage-dialog").close();
  newChat();
  $("prompt").focus();
};
$("manage-search").oninput = fillManageList;
$("select-mode").onclick = () => {
  selecting = !selecting;
  fillManageList();
};
$("select-all").onchange = () => {
  for (const box of $("manage-list").querySelectorAll("input")) box.checked = $("select-all").checked;
  updateSelection();
};
$("delete-selected").onclick = async () => {
  const ids = checkedIds();
  const confirmed = await ask({
    title: ids.length === 1 ? "Delete 1 chat?" : `Delete ${ids.length} chats?`,
    text: "This cannot be undone.",
    ok: "Delete",
  });
  if (!confirmed) return;
  try {
    await api("/api/conversations/delete", "POST", { ids });
    if (ids.includes(currentId)) newChat(projectId);
    await loadSidebar();
    fillManageList();
  } catch (error) {
    $("manage-dialog").close();
    showError("chat-error", error.message);
  }
};

$("chats-menu").onclick = (event) => {
  event.stopPropagation();
  showMenu($("chats-menu"), [{ label: "All chats", run: openManage }]);
};

// google-g.svg is Google's official icon button, unchanged. CSS shows only the G.
const googleLogo = new Image();
googleLogo.onload = () => {
  $("google-logo").querySelector("img").src = googleLogo.src;
  $("google-logo").hidden = false;
}
googleLogo.src = "google-g.svg";

// ---------- Small controls ----------

const closeSidebar = () => $("app").classList.add("collapsed");
$("backdrop").onclick = closeSidebar;
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && mobile.matches) closeSidebar();
});
$("top-new-chat").onclick = () => {
  newChat();
  $("prompt").focus();
};

for (const button of document.querySelectorAll(".theme-toggle")) {
  button.onclick = () => {
    setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  };
}
showThemeIcon();

for (const button of document.querySelectorAll(".reveal")) {
  button.onclick = () => {
    const input = $(button.dataset.for);
    const hidden = input.type === "password";
    input.type = hidden ? "text" : "password";
    button.textContent = hidden ? "Hide" : "Show";
  };
}

for (const button of $("examples").children) {
  button.onclick = () => {
    $("prompt").value = button.textContent;
    resizePrompt();
    $("composer").requestSubmit(); // send right away
  };
}

// ---------- Start ----------

// Web search is shown only when the server has it turned on.
fetch("/api/about").then((response) => response.json()).then((about) => {
  $("search-toggle").hidden = $("web-default").hidden = !about.web_search;
});

// The server sends a short code back after a Google login that did not work.
const GOOGLE_ERRORS = {
  unset: "Google login is not set up. Add the Google client ID and secret to .env.",
  cancelled: "Google login was cancelled.",
  failed: "Google login failed. Try again.",
  exists: "This email already has an account. Log in with your password, then choose Connect Google.",
  taken: "That Google account is already connected to another account.",
  code: "Enter the code from your authenticator app to finish logging in.",
};
const startAddress = location.href;
const googleError = GOOGLE_ERRORS[new URLSearchParams(location.search).get("google")];
if (googleError) history.replaceState(null, "", location.pathname);

setMode("login");
api("/api/me")
  .then((response) => response.json())
  .then(async (user) => {
    await showApp(user);
    if (googleError) showError("chat-error", googleError);
  })
  .catch(() => {
    showAuth();
    if (googleError) showError("auth-error", googleError);
    if (new URL(startAddress).searchParams.get("google") === "code") {
      googleStep = true;
      needCode({ need_code: true });
    }
  });
