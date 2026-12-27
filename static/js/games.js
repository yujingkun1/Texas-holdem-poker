(() => {
  const BASE = window.__BASE_PATH__ || "";
  const $ = (selector) => document.querySelector(selector);
  const state = { mode: "doudizhu", variant: "shanma", sessionId: "", playerId: "p1", selectedCard: "" };
  const modeNames = { doudizhu: "斗地主", baohuang: "保皇", gouji: "够级", uno: "UNO", mahjong: "麻将" };

  function setError(message = "") { $("#game-error").textContent = message; }
  function api(path, options = {}) {
    return fetch(`${BASE}${path}`, { headers: { "Content-Type": "application/json" }, ...options }).then(async (response) => {
      const body = await response.json().catch(() => ({}));
      if (!response.ok || body.ok === false) throw new Error(body.error || "请求失败");
      return body;
    });
  }
  function render(session) {
    if (!session) return;
    $("#empty-view").classList.add("hidden");
    $("#session-view").classList.remove("hidden");
    $("#selected-title").textContent = modeNames[session.mode] || session.mode;
    $("#session-badge").textContent = `房间 ${session.id}`;
    $("#session-id").textContent = session.id;
    $("#current-player").textContent = session.current_player_name || session.current_player;
    $("#draw-count").textContent = `${session.draw_count} 张`;
    $("#table-status").textContent = session.status || "等待操作";
    $("#hand-count").textContent = `${(session.your_hand || []).length} 张`;
    $("#players-strip").innerHTML = (session.players || []).map((player) => `<span class="player-chip ${player.id === session.current_player ? "current" : ""}">${player.name} · ${session.hand_counts[player.id] || 0} 张</span>`).join("");
    $("#hand-cards").innerHTML = (session.your_hand || []).map((card) => `<button type="button" class="hand-card ${card === state.selectedCard ? "selected" : ""}" data-card="${escapeHtml(card)}">${escapeHtml(card)}</button>`).join("");
    $("#history-list").innerHTML = (session.history || []).slice().reverse().map((item) => `<li>${escapeHtml(item)}</li>`).join("");
    $("#color-wrap").classList.toggle("hidden", session.mode !== "uno");
    const actionRow = $("#action-row");
    actionRow.querySelector('[data-action="pass"]').classList.toggle("hidden", !["doudizhu", "baohuang", "gouji"].includes(session.mode));
    actionRow.querySelector('[data-action="draw"]').textContent = session.mode === "mahjong" ? "摸牌" : "摸牌";
    actionRow.querySelector('[data-action="win"]').classList.toggle("hidden", session.mode !== "mahjong");
    $("#play-controls");
  }
  function escapeHtml(value) { return String(value).replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[char])); }
  async function refresh() {
    if (!state.sessionId) return;
    try { const body = await api(`/api/games/session/${state.sessionId}?player_id=${encodeURIComponent(state.playerId)}`); render(body.session); } catch (error) { setError(error.message); }
  }
  async function createSession() {
    setError("");
    try {
      const body = await api("/api/games/session", { method: "POST", body: JSON.stringify({ mode: state.mode, variant: state.variant, host: $("#host-name").value.trim() || "玩家" }) });
      state.sessionId = body.session.id; state.selectedCard = ""; render(body.session);
    } catch (error) { setError(error.message); }
  }
  async function act(action, extra = {}) {
    if (!state.sessionId) { setError("请先创建试玩房间"); return; }
    setError("");
    try {
      const body = await api(`/api/games/session/${state.sessionId}/action`, { method: "POST", body: JSON.stringify({ action, player_id: state.playerId, ...extra }) });
      state.selectedCard = ""; render(body.session);
    } catch (error) { setError(error.message); }
  }
  document.querySelectorAll(".mode-card").forEach((button) => button.addEventListener("click", () => {
    document.querySelectorAll(".mode-card").forEach((item) => item.classList.remove("active")); button.classList.add("active"); state.mode = button.dataset.mode;
    $("#selected-title").textContent = modeNames[state.mode];
  }));
  $("#variant").addEventListener("change", (event) => { state.variant = event.target.value; });
  $("#create-game-form").addEventListener("submit", (event) => { event.preventDefault(); createSession(); });
  $("#hand-cards").addEventListener("click", (event) => { const button = event.target.closest("[data-card]"); if (!button) return; state.selectedCard = button.dataset.card; $("#card-input").value = state.selectedCard; refresh(); });
  $("#play-btn").addEventListener("click", () => {
    const raw = $("#card-input").value.trim() || state.selectedCard;
    const cards = raw ? raw.split(/[\s,，]+/).filter(Boolean) : [];
    act(state.mode === "mahjong" ? "discard" : "play", { cards, card: cards[0] || "", color: $("#color-input").value });
  });
  $("#action-row").addEventListener("click", (event) => { const button = event.target.closest("[data-action]"); if (button) act(button.dataset.action); });
  setInterval(refresh, 4000);
})();
