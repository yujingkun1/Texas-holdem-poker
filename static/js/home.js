(() => {
  const BASE = window.__BASE_PATH__ || "";
  const playerStorageKey = "poker_player_id";
  const profileStorageKey = "poker_profile_v3";

  const tabCreate = document.getElementById("tab-create");
  const tabJoin = document.getElementById("tab-join");
  const tabLobby = document.getElementById("tab-lobby");
  const createForm = document.getElementById("create-form");
  const joinForm = document.getElementById("join-form");
  const lobbyPanel = document.getElementById("lobby-panel");
  const publicRoomsList = document.getElementById("public-rooms-list");
  const lobbyCountBadge = document.getElementById("lobby-count-badge");
  const refreshLobbyBtn = document.getElementById("refresh-lobby-btn");
  const errorText = document.getElementById("home-error");

  const usernameInput = document.getElementById("global-username");
  const avatarPreview = document.getElementById("avatar-preview");
  const previewName = document.getElementById("preview-name");
  const avatarPicker = document.getElementById("avatar-picker");
  const colorPicker = document.getElementById("color-picker");

  const reconnectModal = document.getElementById("reconnect-modal");
  const reconnectMsg = document.getElementById("reconnect-msg");
  const reconnectCancel = document.getElementById("reconnect-cancel");
  const reconnectConfirm = document.getElementById("reconnect-confirm");
  const toastContainer = document.getElementById("toast-container");

  let selectedAvatar = "🃏";
  let selectedColor = "#1f8f63";
  let pendingReconnect = null;

  function showToast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = msg;
    toastContainer.appendChild(el);
    requestAnimationFrame(() => el.classList.add("show"));
    setTimeout(() => {
      el.classList.remove("show");
      setTimeout(() => el.remove(), 260);
    }, 2600);
  }

  function getPlayerId() {
    let pid = window.sessionStorage.getItem(playerStorageKey);
    if (!pid) {
      pid = "P" + Math.random().toString(36).slice(2, 12).toUpperCase();
      window.sessionStorage.setItem(playerStorageKey, pid);
    }
    return pid;
  }

  function loadProfile() {
    try {
      const saved = JSON.parse(window.localStorage.getItem(profileStorageKey) || "{}");
      if (saved.username) usernameInput.value = saved.username;
      if (saved.avatar) selectedAvatar = saved.avatar;
      if (saved.color) selectedColor = saved.color;
    } catch (_) {
      // ignore storage errors
    }
    syncProfileUI();
  }

  function saveProfile() {
    try {
      window.localStorage.setItem(profileStorageKey, JSON.stringify({
        username: usernameInput.value.trim(),
        avatar: selectedAvatar,
        color: selectedColor,
      }));
    } catch (_) {
      // ignore
    }
  }

  function syncProfileUI() {
    avatarPreview.textContent = selectedAvatar;
    avatarPreview.style.background = `linear-gradient(135deg, ${selectedColor}, #0f251b)`;
    previewName.textContent = usernameInput.value.trim() || "神秘牌手";
    for (const btn of avatarPicker.querySelectorAll(".avatar-opt")) {
      btn.classList.toggle("active", btn.dataset.avatar === selectedAvatar);
    }
    for (const btn of colorPicker.querySelectorAll(".color-opt")) {
      btn.classList.toggle("active", btn.dataset.color === selectedColor);
    }
  }

  function setTab(mode) {
    createForm.classList.toggle("hidden", mode !== "create");
    joinForm.classList.toggle("hidden", mode !== "join");
    lobbyPanel.classList.toggle("hidden", mode !== "lobby");
    tabCreate.classList.toggle("active", mode === "create");
    tabJoin.classList.toggle("active", mode === "join");
    tabLobby.classList.toggle("active", mode === "lobby");
    errorText.textContent = "";
    if (mode === "lobby") {
      fetchPublicRooms();
    }
  }

  async function postJson(path, body) {
    const resp = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    let data = {};
    try {
      data = await resp.json();
    } catch (_) {
      data = { ok: false, error: "网络请求失败" };
    }
    if (!resp.ok || !data.ok) {
      const err = new Error(data.error || "请求失败");
      Object.assign(err, data);
      throw err;
    }
    return data;
  }

  function ensureUsername() {
    const name = usernameInput.value.trim();
    if (!name) {
      errorText.textContent = "请先在左侧输入你的牌桌昵称";
      usernameInput.focus();
      showToast("请先输入你的昵称", "error");
      return null;
    }
    saveProfile();
    return name;
  }

  async function attemptJoin(roomCode, extra = {}) {
    const username = ensureUsername();
    if (!username) return;
    errorText.textContent = "";

    const payload = {
      room_code: roomCode.trim().toUpperCase(),
      username,
      avatar: selectedAvatar,
      avatar_color: selectedColor,
      player_id: extra.player_id || getPlayerId(),
      reconnect: !!extra.reconnect,
    };

    try {
      const data = await postJson("/api/join_room", payload);
      window.sessionStorage.setItem(playerStorageKey, data.player_id);
      location.href = `${BASE}/room/${data.room_code}?player_id=${encodeURIComponent(data.player_id)}`;
    } catch (err) {
      if (err.can_reconnect && err.existing_player_id) {
        pendingReconnect = { roomCode: payload.room_code, existingPlayerId: err.existing_player_id };
        reconnectMsg.textContent = `${err.message}。点击下方按钮可以直接以该玩家身份重连回牌桌。`;
        reconnectModal.classList.remove("hidden");
        return;
      }
      errorText.textContent = err.message;
      showToast(err.message, "error");
    }
  }

  async function fetchPublicRooms() {
    try {
      const resp = await fetch(`${BASE}/api/rooms`);
      const data = await resp.json();
      const list = (data && data.ok && Array.isArray(data.rooms)) ? data.rooms : [];
      lobbyCountBadge.textContent = String(list.length);

      if (!list.length) {
        publicRoomsList.innerHTML = `<div class="empty-lobby">暂无公开牌桌，快去创建一个并邀请好友或添加 AI 牌手吧！</div>`;
        return;
      }

      publicRoomsList.innerHTML = "";
      for (const r of list) {
        const card = document.createElement("div");
        card.className = "lobby-room-item";
        const statusBadge = r.game_active
          ? `<span class="tag-pill playing">进行中 · ${r.phase}</span>`
          : `<span class="tag-pill waiting">等待开局</span>`;
        const voiceBadge = r.voice_count > 0
          ? `<span class="tag-pill voice">🎙️ ${r.voice_count}人开麦</span>`
          : "";
        card.innerHTML = `
          <div class="lobby-room-main">
            <div class="lobby-room-title">
              <strong>${escapeHtml(r.room_name)}</strong>
              <span class="room-code-mini">${r.room_code}</span>
            </div>
            <div class="lobby-room-meta">
              <span>👥 ${r.player_count}/${r.max_players}</span>
              <span>🪙 起始 ${r.starting_chips}</span>
              <span>🔥 盲注 ${Math.max(1, Math.floor(r.big_blind / 2))}/${r.big_blind}</span>
              ${statusBadge}
              ${voiceBadge}
            </div>
          </div>
          <button type="button" class="btn-gold btn-sm join-quick-btn" data-code="${r.room_code}" ${r.player_count >= r.max_players ? "disabled" : ""}>
            ${r.player_count >= r.max_players ? "已满" : "入座"}
          </button>
        `;
        publicRoomsList.appendChild(card);
      }
    } catch (_) {
      publicRoomsList.innerHTML = `<div class="empty-lobby">加载失败，请点击刷新重试</div>`;
    }
  }

  function escapeHtml(str) {
    return String(str || "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
    }[ch]));
  }

  // Event bindings
  usernameInput.addEventListener("input", () => {
    syncProfileUI();
    saveProfile();
  });

  avatarPicker.addEventListener("click", (e) => {
    const btn = e.target.closest(".avatar-opt");
    if (!btn) return;
    selectedAvatar = btn.dataset.avatar;
    syncProfileUI();
    saveProfile();
  });

  colorPicker.addEventListener("click", (e) => {
    const btn = e.target.closest(".color-opt");
    if (!btn) return;
    selectedColor = btn.dataset.color;
    syncProfileUI();
    saveProfile();
  });

  tabCreate.addEventListener("click", () => setTab("create"));
  tabJoin.addEventListener("click", () => setTab("join"));
  tabLobby.addEventListener("click", () => setTab("lobby"));
  refreshLobbyBtn.addEventListener("click", () => fetchPublicRooms());

  document.querySelectorAll(".preset-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".preset-chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      createForm.querySelector("input[name='starting_chips']").value = chip.dataset.chips;
      createForm.querySelector("input[name='big_blind']").value = chip.dataset.bb;
    });
  });

  createForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = ensureUsername();
    if (!username) return;
    errorText.textContent = "";

    const form = new FormData(createForm);
    const payload = {
      username,
      avatar: selectedAvatar,
      avatar_color: selectedColor,
      room_name: String(form.get("room_name") || "").trim(),
      starting_chips: Number(form.get("starting_chips")),
      big_blind: Number(form.get("big_blind")),
      max_players: Number(form.get("max_players")),
      turn_timeout: Number(form.get("turn_timeout")),
      is_public: form.get("is_public") === "on",
      allow_rebuy: form.get("allow_rebuy") === "on",
      player_id: getPlayerId(),
    };

    try {
      const data = await postJson("/api/create_room", payload);
      window.sessionStorage.setItem(playerStorageKey, data.player_id);
      showToast(`牌桌 ${data.room_code} 已创建，正在入座...`, "success");
      setTimeout(() => {
        location.href = `${BASE}/room/${data.room_code}?player_id=${encodeURIComponent(data.player_id)}`;
      }, 280);
    } catch (err) {
      errorText.textContent = err.message;
      showToast(err.message, "error");
    }
  });

  joinForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const form = new FormData(joinForm);
    const code = String(form.get("room_code") || "").trim().toUpperCase();
    if (!code) {
      errorText.textContent = "请输入房间码";
      return;
    }
    attemptJoin(code);
  });

  publicRoomsList.addEventListener("click", (e) => {
    const btn = e.target.closest(".join-quick-btn");
    if (!btn || btn.disabled) return;
    attemptJoin(btn.dataset.code);
  });

  reconnectCancel.addEventListener("click", () => {
    reconnectModal.classList.add("hidden");
    pendingReconnect = null;
  });

  reconnectConfirm.addEventListener("click", () => {
    if (!pendingReconnect) return;
    const { roomCode, existingPlayerId } = pendingReconnect;
    reconnectModal.classList.add("hidden");
    pendingReconnect = null;
    attemptJoin(roomCode, { reconnect: true, player_id: existingPlayerId });
  });

  // Init
  loadProfile();
  fetchPublicRooms();
  setInterval(fetchPublicRooms, 12000);

  // Support invite link ?join=ABCDEF
  const params = new URLSearchParams(window.location.search);
  const joinCode = (params.get("join") || "").trim().toUpperCase();
  if (joinCode) {
    setTab("join");
    joinForm.querySelector("input[name='room_code']").value = joinCode;
    showToast(`已通过邀请链接填入房间码 ${joinCode}`, "info");
    if (!usernameInput.value.trim()) {
      usernameInput.focus();
    }
  }
})();
