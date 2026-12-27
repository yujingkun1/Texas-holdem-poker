(() => {
  const BASE = window.__BASE_PATH__ || "";
  const $ = (selector) => document.querySelector(selector);
  const modeNames = { doudizhu: "斗地主", baohuang: "保皇", gouji: "够级", uno: "UNO", mahjong: "麻将" };
  const state = {
    mode: new URLSearchParams(window.location.search).get("mode") || "doudizhu",
    variant: new URLSearchParams(window.location.search).get("variant") || "shanma",
    sessionId: new URLSearchParams(window.location.search).get("session") || "",
    playerId: new URLSearchParams(window.location.search).get("player_id") || "",
    session: null,
    selectedCards: new Set(),
    socket: null,
    voice: null,
    realtimeReady: false,
  };

  function escapeHtml(value) { return String(value).replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[char])); }
  function setError(message = "") { $("#game-error").textContent = message; }
  function api(path, options = {}) {
    return fetch(`${BASE}${path}`, { headers: { "Content-Type": "application/json" }, ...options }).then(async (response) => {
      const body = await response.json().catch(() => ({}));
      if (!response.ok || body.ok === false) throw new Error(body.error || "请求失败");
      return body;
    });
  }
  function setActiveMode() {
    document.querySelectorAll(".mode-card").forEach((item) => item.classList.toggle("active", item.dataset.mode === state.mode));
    $("#selected-title").textContent = modeNames[state.mode] || state.mode;
    $("#variant-wrap").classList.toggle("hidden", state.mode !== "mahjong");
  }
  function inviteUrl(sessionId) {
    return `${window.location.origin}${BASE}/games?session=${encodeURIComponent(sessionId)}`;
  }
  function renderPlayers(session) {
    $("#players-strip").innerHTML = (session.players || []).map((player) => {
      const bot = player.is_bot ? "AI" : (player.connected ? "在线" : "离线");
      const voice = player.voice_joined ? " · 语音" : "";
      return `<span class="player-chip ${player.id === session.current_player ? "current" : ""} ${player.connected ? "online" : ""}">${escapeHtml(player.name)} · ${bot}${voice} · ${session.hand_counts[player.id] || 0} 张</span>`;
    }).join("");
  }
  function renderCards(session) {
    const renderer = window.CardRenderer;
    const hand = session.your_hand || [];
    $("#hand-cards").innerHTML = renderer
      ? hand.map((card) => renderer.button(card, state.selectedCards.has(card))).join("")
      : hand.map((card) => `<button class="hand-card" data-card="${escapeHtml(card)}">${escapeHtml(card)}</button>`).join("");
    const top = session.top_discard ? [session.top_discard] : [];
    const last = session.last_play || [];
    $("#table-cards").innerHTML = renderer ? top.map((card) => renderer.staticCard(card)).join("") : top.join(" ");
    $("#last-play-cards").innerHTML = renderer ? last.map((card) => renderer.staticCard(card)).join("") : last.join(" ");
  }
  function renderChat(session) {
    const history = (session.chat_history || []);
    if (history.length) $("#hub-chat-messages").innerHTML = history.map((msg) => `<div class="hub-chat-line"><b>${escapeHtml(msg.player_name)}</b><span>${escapeHtml(msg.text)}</span></div>`).join("");
  }
  function render(session) {
    if (!session) return;
    state.session = session;
    state.mode = session.mode;
    state.variant = session.variant || state.variant;
    setActiveMode();
    $("#empty-view").classList.add("hidden");
    $("#session-view").classList.remove("hidden");
    $("#session-badge").textContent = `房间 ${session.id}`;
    $("#session-id").textContent = session.id;
    $("#current-player").textContent = session.current_player_name || session.current_player;
    $("#draw-count").textContent = `${session.draw_count} 张`;
    $("#table-status").textContent = session.status || "等待操作";
    $("#hand-count").textContent = `${(session.your_hand || []).length} 张`;
    $("#invite-url").value = inviteUrl(session.id);
    renderPlayers(session);
    renderCards(session);
    renderChat(session);
    $("#history-list").innerHTML = (session.history || []).slice().reverse().map((item) => `<li>${escapeHtml(item)}</li>`).join("");
    $("#color-wrap").classList.toggle("hidden", session.mode !== "uno");
    const actionRow = $("#action-row");
    actionRow.querySelector('[data-action="pass"]').classList.toggle("hidden", !["doudizhu", "baohuang", "gouji"].includes(session.mode));
    actionRow.querySelector('[data-action="win"]').classList.toggle("hidden", session.mode !== "mahjong");
    const mine = session.current_player === state.playerId;
    document.querySelectorAll("#action-row button, #play-btn").forEach((button) => { button.disabled = !mine || Boolean(session.winner); });
    $("#table-status").classList.toggle("my-turn", mine);
    if (state.sessionId && window.history.replaceState) {
      const url = `${BASE}/games?session=${encodeURIComponent(state.sessionId)}&player_id=${encodeURIComponent(state.playerId)}`;
      window.history.replaceState({}, "", url);
    }
  }
  function appendChat(message) {
    const box = $("#hub-chat-messages");
    const row = document.createElement("div"); row.className = "hub-chat-line";
    row.innerHTML = `<b>${escapeHtml(message.player_name || "牌友")}</b><span>${escapeHtml(message.text || "")}</span>`;
    box.appendChild(row); box.scrollTop = box.scrollHeight;
  }
  function voiceSocketProxy() {
    return {
      emit: (event, payload) => state.socket && state.socket.emit(`hub_${event}`, payload),
      on: (event, callback) => state.socket && state.socket.on(`hub_${event}`, callback),
    };
  }
  function ensureVoice() {
    if (state.voice || !state.socket || !state.sessionId || !window.PokerVoiceEngine) return;
    state.voice = new window.PokerVoiceEngine({
      socket: voiceSocketProxy(),
      roomCode: state.sessionId,
      playerId: state.playerId,
      onToast: (message) => { setError(message); setTimeout(() => setError(""), 3500); },
      onSpeakingChange: () => {},
      onPeersChange: () => {},
    });
  }
  function connectRealtime() {
    if (typeof window.io !== "function") return;
    if (!state.socket) {
      state.socket = window.io({ path: `${BASE}/socket.io` });
      state.socket.on("connect", () => {
        state.realtimeReady = true;
        if (state.sessionId) joinRealtime();
      });
      state.socket.on("disconnect", () => { state.realtimeReady = false; setError("实时连接暂时断开，正在重连…"); });
      state.socket.on("hub_joined", (payload) => {
        if (!payload.ok) { setError(payload.error || "加入失败"); return; }
        state.playerId = payload.player_id; render(payload.session); ensureVoice();
        sessionStorage.setItem(`royal_hub_player_${state.sessionId}`, state.playerId);
      });
      state.socket.on("hub_state", (payload) => { if (payload && payload.session) render(payload.session); });
      state.socket.on("hub_action_error", (payload) => setError(payload.message || "出牌失败"));
      state.socket.on("hub_chat_message", appendChat);
      state.socket.on("hub_presence", () => {});
    }
    if (state.sessionId && state.socket.connected) joinRealtime();
  }
  function joinRealtime() {
    if (!state.socket || !state.sessionId) return;
    const stored = sessionStorage.getItem(`royal_hub_player_${state.sessionId}`) || state.playerId;
    state.socket.emit("hub_join", { session_id: state.sessionId, player_id: stored || "", name: $("#host-name").value.trim() || "牌友" });
  }
  async function createSession() {
    setError("");
    try {
      const body = await api("/api/games/session", { method: "POST", body: JSON.stringify({ mode: state.mode, variant: state.variant, host: $("#host-name").value.trim() || "玩家" }) });
      state.sessionId = body.session.id; state.playerId = "p1"; state.selectedCards.clear(); render(body.session); connectRealtime();
    } catch (error) { setError(error.message); }
  }
  async function joinSession(sessionId) {
    state.sessionId = (sessionId || "").trim().toUpperCase();
    if (!state.sessionId) { setError("请输入房间码"); return; }
    connectRealtime();
    if (state.socket && state.socket.connected) joinRealtime();
    else {
      try {
        const body = await api(`/api/games/session/${state.sessionId}/join`, { method: "POST", body: JSON.stringify({ name: $("#host-name").value.trim() || "牌友", player_id: state.playerId }) });
        state.playerId = body.player_id; render(body.session); connectRealtime();
      } catch (error) { setError(error.message); }
    }
  }
  function act(action, extra = {}) {
    if (!state.sessionId) { setError("请先创建或加入房间"); return; }
    setError("");
    if (state.socket && state.socket.connected) state.socket.emit("hub_action", { session_id: state.sessionId, player_id: state.playerId, action, ...extra });
    else api(`/api/games/session/${state.sessionId}/action`, { method: "POST", body: JSON.stringify({ action, player_id: state.playerId, ...extra }) }).then((body) => render(body.session)).catch((error) => setError(error.message));
    state.selectedCards.clear();
  }
  document.querySelectorAll(".mode-card").forEach((button) => button.addEventListener("click", () => { state.mode = button.dataset.mode; setActiveMode(); }));
  $("#variant").value = state.variant;
  $("#variant").addEventListener("change", (event) => { state.variant = event.target.value; });
  $("#create-game-form").addEventListener("submit", (event) => { event.preventDefault(); createSession(); });
  $("#join-game-form").addEventListener("submit", (event) => { event.preventDefault(); joinSession($("#join-session-id").value); });
  $("#hand-cards").addEventListener("click", (event) => {
    const button = event.target.closest("[data-card]"); if (!button) return;
    const card = button.dataset.card;
    if (state.mode === "doudizhu" || state.mode === "baohuang" || state.mode === "gouji") {
      if (state.selectedCards.has(card)) state.selectedCards.delete(card); else state.selectedCards.add(card);
    } else { state.selectedCards.clear(); state.selectedCards.add(card); }
    $("#card-input").value = Array.from(state.selectedCards).join(" "); render(state.session);
  });
  $("#play-btn").addEventListener("click", () => {
    const raw = $("#card-input").value.trim() || Array.from(state.selectedCards).join(" ");
    const cards = raw ? raw.split(/[\s,，]+/).filter(Boolean) : [];
    act(state.mode === "mahjong" ? "discard" : "play", { cards, card: cards[0] || "", color: $("#color-input").value });
  });
  $("#action-row").addEventListener("click", (event) => { const button = event.target.closest("[data-action]"); if (button) act(button.dataset.action); });
  $("#hub-chat-form").addEventListener("submit", (event) => { event.preventDefault(); const text = $("#hub-chat-input").value.trim(); if (!text || !state.socket) return; state.socket.emit("hub_chat", { session_id: state.sessionId, player_id: state.playerId, text }); $("#hub-chat-input").value = ""; });
  $("#copy-invite-btn").addEventListener("click", async () => { try { await navigator.clipboard.writeText($("#invite-url").value); setError("邀请链接已复制"); setTimeout(() => setError(""), 1800); } catch (_) { $("#invite-url").select(); document.execCommand("copy"); } });
  setActiveMode();
  connectRealtime();
  if (state.sessionId) joinRealtime();
})();
