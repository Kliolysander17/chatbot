"use strict";

// The settings window, "forgot password", and keyboard shortcuts.
// Uses the helpers in app.js. initSettings() is called once from there.

let account = {}; // the logged-in user, as /api/me returns it
let settings = {};
let saveTimer;

function settingsMessage(text, failed = false) {
  $("settings-message").textContent = text;
  $("settings-message").className = failed ? "error" : "";
}

// Run a request from the settings window and show what happened.
async function attempt(work, done = "") {
  settingsMessage("");
  try {
    await work();
    if (done) settingsMessage(done);
  } catch (error) {
    settingsMessage(error.message, true);
  }
}

async function refreshAccount() {
  account = await (await api("/api/me")).json();
  settings = account.settings;
  applySettings();
  showAccount();
}

// Appearance and behavior choices that the browser applies itself.
function applySettings() {
  savedTheme = settings.theme;
  try {
    localStorage.setItem("theme", settings.theme);
  } catch {
    // The account still remembers the choice.
  }
  applyTheme(settings.theme);
  showThemeIcon();
  const root = document.documentElement.dataset;
  root.textsize = settings.text_size;
  root.width = settings.width;
  root.motion = settings.reduce_motion ? "reduce" : "normal";
}

function setTheme(theme) {
  settings.theme = theme;
  applySettings();
  if (!$("app").hidden) saveSettings();
}

function saveSettings() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(
    () => attempt(() => api("/api/me/settings", "PUT", settings), "Saved."), 300,
  );
}

function showAvatar() {
  username = account.username;
  $("account-name").textContent = settings.nickname || account.username;
  const avatar = $("avatar");
  avatar.className = `avatar ${settings.avatar_color}`;
  if (account.has_avatar) {
    const image = document.createElement("img");
    image.src = `/api/me/avatar?v=${account.avatarVersion ?? 0}`;
    image.alt = "";
    avatar.replaceChildren(image);
  } else {
    avatar.textContent = (settings.nickname || account.username)[0].toUpperCase();
  }
}

// Fill in every part of the window that depends on the account.
function showAccount() {
  showAvatar();
  for (const field of document.querySelectorAll("[data-setting]")) {
    const value = settings[field.dataset.setting];
    if (field.type === "checkbox") field.checked = value;
    else if (document.activeElement !== field) field.value = value;
  }
  $("rate-value").textContent = `${Number(settings.rate).toFixed(1)}x`;
  for (const swatch of document.querySelectorAll(".swatch")) {
    swatch.setAttribute("aria-pressed", swatch.dataset.color === settings.avatar_color);
  }
  $("new-username").value = account.username;
  $("new-email").value = account.email ?? "";
  $("avatar-remove").disabled = !account.has_avatar;
  $("current-field").hidden = !account.has_password;
  $("password-button").textContent = account.has_password ? "Change password" : "Set password";
  $("email-status").textContent = !account.email
    ? "No email yet. Add one so you can reset your password."
    : `${account.email} (${account.email_verified ? "verified" : "not verified"})`;
  $("verify-box").hidden = !account.email || account.email_verified;
  for (const element of document.querySelectorAll(".needs-confirm")) {
    element.hidden = !account.email && !account.has_password;
  }
  $("google-status").textContent = !account.google
    ? "Not connected."
    : account.has_password ? "Connected." : "Connected. Set a password before disconnecting.";
  $("google-button").textContent = account.google ? "Disconnect Google" : "Connect Google";
  $("google-button").disabled = account.google && !account.has_password;
  $("totp-status").textContent = account.two_factor ? "On." : "Off.";
  $("totp-button").textContent = account.two_factor ? "Turn off" : "Set up";
  $("confirm-label").textContent = account.has_password
    ? (account.email ? "Password or emailed code" : "Password") : `Type "${account.username}" to confirm`;
  $("delete-confirm").type = account.has_password ? "password" : "text";
  $("send-code").hidden = !account.email;
  $("code-hint").hidden = !account.email || !account.has_password;
}

function deviceName(agent) {
  const browser = [["Edg/", "Edge"], ["OPR/", "Opera"], ["Firefox/", "Firefox"],
    ["Chrome/", "Chrome"], ["Safari/", "Safari"]].find(([key]) => agent.includes(key));
  const system = [["Android", "Android"], ["iPhone", "iPhone"], ["iPad", "iPad"],
    ["Windows", "Windows"], ["Mac OS", "macOS"], ["Linux", "Linux"]]
    .find(([key]) => agent.includes(key));
  return `${browser?.[1] ?? "Browser"} on ${system?.[1] ?? "unknown device"}`;
}

function line(text, button) {
  const item = document.createElement("li");
  const label = document.createElement("span");
  label.textContent = text;
  item.append(label);
  if (button) item.append(button);
  return item;
}

async function loadSessions() {
  const sessions = await (await api("/api/me/sessions")).json();
  $("session-list").replaceChildren(...sessions.map((session) => {
    const when = session.last_seen
      ? new Date(session.last_seen * 1000).toLocaleString() : "unknown";
    let remove = null;
    if (!session.current) {
      remove = document.createElement("button");
      remove.type = "button";
      remove.className = "chip-button";
      remove.textContent = "Log out";
      remove.onclick = () => attempt(async () => {
        await api(`/api/me/sessions/${session.id}`, "DELETE");
        await loadSessions();
      }, "Device logged out.");
    }
    const here = session.current ? " (this device)" : "";
    return line(`${deviceName(session.user_agent)}${here}, last used ${when}`, remove);
  }));
}

async function loadRatings() {
  const ratings = await (await api("/api/me/ratings")).json();
  $("ratings-reset").disabled = ratings.length === 0;
  $("rating-list").replaceChildren(...(ratings.length
    ? ratings.map((item) => line(`${item.value > 0 ? "Liked" : "Disliked"}: ${item.note || item.text}`))
    : [line("Nothing yet. Rate answers with the thumbs.")]));
}

function showTab(name) {
  for (const tab of document.querySelectorAll("[data-tab]")) {
    tab.setAttribute("aria-selected", tab.dataset.tab === name);
  }
  for (const panel of document.querySelectorAll("[data-panel]")) {
    panel.hidden = panel.dataset.panel !== name;
  }
  settingsMessage("");
}

async function openSettings(tab = "profile") {
  if ($("app").hidden || $("settings-dialog").open) return;
  $("menu").hidden = true;
  showTab(tab);
  for (const id of ["password-form", "delete-form"]) $(id).reset();
  $("totp-setup").hidden = true;
  $("recovery").hidden = true;
  $("settings-dialog").showModal();
  await attempt(async () => {
    await refreshAccount();
    await Promise.all([loadSessions(), loadRatings()]);
    const about = await (await api("/api/about")).json();
    $("about-version").textContent = `Stod ${about.version}`;
    if (about.github) {
      const links = [["Source code", about.github], ["Report a bug or send feedback", `${about.github}/issues/new`]];
      $("about-links").replaceChildren(...links.flatMap(([text, url]) => {
        const link = document.createElement("a");
        Object.assign(link, { href: url, textContent: text, target: "_blank", rel: "noopener noreferrer" });
        return [link, document.createElement("br")];
      }));
    } else {
      $("about-links").textContent = "Set GITHUB_URL in .env to show the source and feedback links.";
    }
  });
}

function fillVoices() {
  const voices = window.speechSynthesis?.getVoices() ?? [];
  $("voice-list").replaceChildren(
    new Option("Automatic", ""),
    ...voices.map((voice) => new Option(`${voice.name} (${voice.lang})`, voice.name)),
  );
  $("voice-list").value = settings.voice ?? "";
}

// Shrink a picture to a small square before sending it.
async function shrinkPicture(file) {
  const bitmap = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 160;
  const side = Math.min(bitmap.width, bitmap.height);
  canvas.getContext("2d").drawImage(
    bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, 160, 160,
  );
  return canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
}

function initSettings() {
  $("settings-close").onclick = () => $("settings-dialog").close();
  for (const tab of document.querySelectorAll("[data-tab]")) {
    tab.onclick = () => showTab(tab.dataset.tab);
  }

  for (const field of document.querySelectorAll("[data-setting]")) {
    field.onchange = async () => {
      const key = field.dataset.setting;
      let value = field.type === "checkbox" ? field.checked : field.value;
      if (key === "rate" || key === "delete_after_days") value = Number(value);
      if (key === "delete_after_days" && value) {
        const confirmed = await ask({
          title: "Delete old chats automatically?",
          text: `Chats not used for ${value} days are permanently deleted, starting now.`,
          ok: "Turn on",
        });
        if (!confirmed) return showAccount();
      }
      settings[key] = value;
      applySettings();
      showAccount();
      saveSettings();
      if (key === "web_search") $("search-toggle").setAttribute("aria-pressed", value);
      if (key === "delete_after_days") setTimeout(loadSidebar, 800);
      if (key === "nickname") greet();
    };
  }

  for (const swatch of document.querySelectorAll(".swatch")) {
    swatch.onclick = () => {
      settings.avatar_color = swatch.dataset.color;
      showAccount();
      saveSettings();
    };
  }

  $("username-form").onsubmit = (event) => {
    event.preventDefault();
    attempt(async () => {
      await api("/api/me/username", "PUT", { username: $("new-username").value });
      await refreshAccount();
    }, "Username changed.");
  };

  $("avatar-upload").onclick = () => $("avatar-file").click();
  $("avatar-file").onchange = () => {
    const file = $("avatar-file").files[0];
    $("avatar-file").value = "";
    if (!file) return;
    attempt(async () => {
      const data = await shrinkPicture(file).catch(() => {
        throw new Error("That picture could not be read.");
      });
      await api("/api/me/avatar", "PUT", { data });
      account.has_avatar = true;
      account.avatarVersion = Date.now();
      showAccount();
    }, "Picture saved.");
  };
  $("avatar-remove").onclick = () => attempt(async () => {
    await api("/api/me/avatar", "DELETE");
    await refreshAccount();
  }, "Picture removed.");

  $("send-code").onclick = () => attempt(
    () => api("/api/me/code", "POST"),
    `Code sent to ${account.email}. You can use it wherever a password or code is asked.`,
  );

  $("password-form").onsubmit = (event) => {
    event.preventDefault();
    attempt(async () => {
      await api("/api/me/password", "PUT", {
        current: $("current-password").value,
        new: $("new-password").value,
      });
      $("password-form").reset();
      await refreshAccount();
      await loadSessions();
    }, "Password saved.");
  };

  $("email-form").onsubmit = (event) => {
    event.preventDefault();
    attempt(async () => {
      await api("/api/me/email", "PUT", { email: $("new-email").value, confirm: $("email-confirm").value });
      $("email-confirm").value = "";
      await refreshAccount();
    }, "Email saved.");
  };
  $("verify-send").onclick = () => $("send-code").onclick();
  $("verify-check").onclick = () => attempt(async () => {
    await api("/api/me/email/verify", "POST", { code: $("verify-code").value });
    $("verify-code").value = "";
    await refreshAccount();
  }, "Email verified.");

  // Sensitive actions ask for the password (or an emailed code) in a small window.
  const askSecret = (title) => ask({
    title, text: "Enter your password, or a code from Email me a code in Account and security.", value: "", ok: "Continue",
    secret: true,
  });

  $("google-button").onclick = async () => {
    if (!account.google) return location.assign("/api/auth/google/start");
    const confirm = await askSecret("Disconnect Google?");
    if (confirm === null) return;
    attempt(async () => {
      await api("/api/me/google/disconnect", "POST", { confirm });
      await refreshAccount();
    }, "Google disconnected.");
  };

  $("totp-button").onclick = async () => {
    const confirm = await askSecret(account.two_factor ? "Turn off two-step verification?" : "Set up two-step verification");
    if (confirm === null) return;
    if (!account.two_factor) {
      attempt(async () => {
        const { secret } = await (await api("/api/me/2fa/setup", "POST", { confirm })).json();
        $("totp-secret").textContent = secret;
        $("totp-qr").src = `/api/me/2fa/qr?v=${Date.now()}`;
        $("totp-code").value = "";
        $("totp-setup").hidden = false;
      });
      return;
    }
    const code = await ask({ title: "Authenticator code", text: "A recovery code works too.", value: "", ok: "Turn off" });
    if (code === null) return;
    attempt(async () => {
      await api("/api/me/2fa/disable", "POST", { confirm, code });
      $("recovery").hidden = true;
      await refreshAccount();
    }, "Two-step verification is off.");
  };
  $("totp-enable").onclick = () => attempt(async () => {
    const response = await api("/api/me/2fa/enable", "POST", { code: $("totp-code").value });
    $("recovery-codes").textContent = (await response.json()).recovery_codes.join("\n");
    $("totp-setup").hidden = true;
    $("recovery").hidden = false;
    await refreshAccount();
  }, "Two-step verification is on.");

  const leave = () => {
    history.replaceState(null, "", location.pathname);
    showAuth();
  };
  $("logout-here").onclick = () => attempt(async () => {
    await api("/api/logout", "POST");
    leave();
  });
  $("logout-all").onclick = () => attempt(async () => {
    await api("/api/me/sessions/logout-all", "POST");
    leave();
  });

  $("ratings-reset").onclick = () => attempt(async () => {
    await api("/api/me/ratings", "DELETE");
    await loadRatings();
    if (currentId !== null) await openChat(currentId);
  }, "Ratings reset.");

  $("delete-chats").onclick = async () => {
    const confirmed = await ask({ title: "Delete all chats?", text: "This cannot be undone.", ok: "Delete all" });
    if (!confirmed) return;
    attempt(async () => {
      await api("/api/me/chats", "DELETE");
      newChat();
      await loadSidebar();
    }, "All chats deleted.");
  };

  $("delete-form").onsubmit = (event) => {
    event.preventDefault();
    if (!$("delete-confirm").value) return;
    attempt(async () => {
      await api("/api/me/delete", "POST", { confirm: $("delete-confirm").value });
      leave();
    });
  };

  fillVoices();
  window.speechSynthesis?.addEventListener("voiceschanged", fillVoices);
  $("voice-test").onclick = () => {
    const button = $("voice-test");
    stopReading();
    readAloud("Hello, this is how I sound. Halo, begini suara saya.", button, "Test voice");
  };

  // ---------- Forgot password ----------

  let codeSent = false;
  $("forgot-link").onclick = () => {
    codeSent = false;
    $("forgot-form").reset();
    $("forgot-step2").hidden = true;
    $("forgot-message").textContent = "";
    $("forgot-submit").textContent = "Send code";
    const typed = $("username").value;
    if (typed.includes("@")) $("forgot-email").value = typed;
    $("forgot-dialog").showModal();
  };
  $("forgot-cancel").onclick = () => $("forgot-dialog").close();
  $("forgot-form").onsubmit = async (event) => {
    event.preventDefault();
    const message = $("forgot-message");
    message.className = "";
    try {
      if (!codeSent) {
        await api("/api/password/forgot", "POST", { email: $("forgot-email").value });
        codeSent = true;
        $("forgot-step2").hidden = false;
        $("forgot-submit").textContent = "Set new password";
        message.textContent = "If that email has an account, a code was sent. It works for 15 minutes.";
        return;
      }
      await api("/api/password/reset", "POST", {
        email: $("forgot-email").value,
        code: $("forgot-code").value,
        password: $("forgot-password").value,
      });
      $("forgot-dialog").close();
      showError("auth-error", "Password changed. Log in with the new one.");
    } catch (error) {
      message.textContent = error.message;
      message.className = "error";
    }
  };

  // ---------- Keyboard shortcuts ----------

  document.addEventListener("keydown", (event) => {
    if ($("app").hidden || document.querySelector("dialog[open]")) return;
    const command = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();
    if (command && key === "k") {
      event.preventDefault();
      $("app").classList.remove("collapsed");
      $("search").focus();
    } else if (command && event.shiftKey && key === "o") {
      event.preventDefault();
      newChat();
      $("prompt").focus();
    } else if (command && key === ",") {
      event.preventDefault();
      openSettings();
    } else if (key === "escape" && viewingReply()) {
      stopReply();
    }
  });
}
