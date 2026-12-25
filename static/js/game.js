(() => {
  const BASE = window.__BASE_PATH__ || "";
  const roomCode = window.__ROOM_CODE__;
  const playerId = window.__PLAYER_ID__;
  const SFX = window.PokerSFX;

  // DOM References
  const hudRoomName = document.getElementById("hud-room-name");
  const hudBlinds = document.getElementById("hud-blinds");
  const copyRoomCodeBtn = document.getElementById("copy-room-code");
  const leaveBtn = document.getElementById("leave-btn");
  const addBotTopBtn = document.getElementById("add-bot-top-btn");
  const addBotDockBtn = document.getElementById("add-bot-dock-btn");
  const statsBtn = document.getElementById("stats-btn");
  const guideBtn = document.getElementById("guide-btn");
  const themeBtn = document.getElementById("theme-btn");
  const sfxBtn = document.getElementById("sfx-btn");
  const roomSettingsBtn = document.getElementById("room-settings-btn");
  const chatToggleBtn = document.getElementById("chat-toggle-btn");
  const chatUnreadDot = document.getElementById("chat-unread-dot");

  const phaseBadge = document.getElementById("phase-badge");
  const potValueEl = document.getElementById("pot-value");
  const handNumPill = document.getElementById("hand-num-pill");
  const communityEl = document.getElementById("community-cards");
  const statusBanner = document.getElementById("status-banner");
  const resultBanner = document.getElementById("result-banner");
  const seatsLayer = document.getElementById("seats-layer");

  const waitingControls = document.getElementById("waiting-controls");
  const actionControls = document.getElementById("action-controls");
  const watchingBar = document.getElementById("watching-bar");
  const watchingText = document.getElementById("watching-text");
  const readyBtn = document.getElementById("ready-btn");
  const rebuyBtn = document.getElementById("rebuy-btn");
  const showHandBtn = document.getElementById("show-hand-btn");
  const rabbitBtn = document.getElementById("rabbit-btn");
  const myStrengthPill = document.getElementById("my-strength-pill");
  const myStrengthText = document.getElementById("my-strength-text");

  const raiseSlider = document.getElementById("raise-slider");
  const raiseAmount = document.getElementById("raise-amount");
  const raiseMinus = document.getElementById("raise-minus");
  const raisePlus = document.getElementById("raise-plus");
  const raiseBtn = document.getElementById("raise-btn");
  const potPresets = document.getElementById("pot-presets");

  const emoteToggleBtn = document.getElementById("emote-toggle-btn");
  const emotePopover = document.getElementById("emote-popover");
  const seatMenuPopover = document.getElementById("seat-menu-popover");
  const throwLayer = document.getElementById("throw-layer");
  const danmakuLayer = document.getElementById("danmaku-layer");

  const chatDrawer = document.getElementById("chat-drawer");
  const chatCloseBtn = document.getElementById("chat-close-btn");
  const drawerTabChat = document.getElementById("drawer-tab-chat");
  const drawerTabLog = document.getElementById("drawer-tab-log");
  const chatPanel = document.getElementById("chat-panel");
  const logPanel = document.getElementById("log-panel");
  const chatMessagesEl = document.getElementById("chat-messages");
  const actionLogListEl = document.getElementById("action-log-list");
  const chatForm = document.getElementById("chat-form");
  const chatInput = document.getElementById("chat-input");
  const danmakuToggle = document.getElementById("danmaku-toggle");

  const statsTbody = document.getElementById("stats-tbody");
  const settingsForm = document.getElementById("settings-form");
  const dialogModal = document.getElementById("dialog-modal");
  const dialogTitle = document.getElementById("dialog-title");
  const dialogDesc = document.getElementById("dialog-desc");
  const dialogInputWrap = document.getElementById("dialog-input-wrap");
  const dialogInput = document.getElementById("dialog-input");
  const dialogCancel = document.getElementById("dialog-cancel");
  const dialogConfirm = document.getElementById("dialog-confirm");
  const toastContainer = document.getElementById("toast-container");

  // Socket.IO connection supporting subpath (/poker/socket.io)
  const socket = typeof window.io === "function"
    ? window.io({ path: `${BASE}/socket.io` })
    : null;

  // Radial seat positions (Hero ALWAYS index 0 at bottom center)
  // Coordinates are percentages (x, y) inside .table-stage
  const SEAT_LAYOUTS = {
    1: [[50, 88]],
    2: [[50, 88], [50, 10]],
    3: [[50, 88], [14, 24], [86, 24]],
    4: [[50, 88], [9, 50], [50, 10], [91, 50]],
    5: [[50, 88], [10, 62], [20, 15], [80, 15], [90, 62]],
    6: [[50, 88], [9, 64], [15, 19], [50, 9], [85, 19], [91, 64]],
    7: [[50, 88], [10, 72], [9, 34], [32, 10], [68, 10], [91, 34], [90, 72]],
    8: [[50, 88], [12, 74], [7, 42], [22, 13], [50, 8], [78, 13], [93, 42], [88, 74]],
    9: [[50, 88], [14, 78], [6, 48], [16, 17], [39, 9], [61, 9], [84, 17], [94, 48], [86, 78]],
  };

  const PHASE_ZH = {
    waiting: "等待开局",
    preflop: "翻前 · PREFLOP",
    flop: "翻牌 · FLOP",
    turn: "转牌 · TURN",
    river: "河牌 · RIVER",
  };

  const PROP_META = {
    tomato: { emoji: "🍅", label: "番茄", burst: "💥" },
    rose: { emoji: "🌹", label: "玫瑰", burst: "✨" },
    champagne: { emoji: "🥂", label: "敬酒", burst: "🎉" },
    bomb: { emoji: "💣", label: "炸弹", burst: "💥" },
    fish: { emoji: "🐟", label: "咸鱼", burst: "💦" },
    crown: { emoji: "👑", label: "皇冠", burst: "🌟" },
  };

  const THEMES = ["emerald", "royal", "crimson"];
  const THEME_NAMES = { emerald: "经典祖母绿", royal: "皇家午夜蓝", crimson: "蒙特卡洛酒红" };

  let lastState = null;
  let revealHandKey = null;
  const revealedCardKeys = new Set();
  let boardTimers = [];
  let boardAnimSig = "";
  let boardAnimActive = false;
  let renderedChatIds = new Set();
  let turnSyncAt = 0;
  let turnRemainingAtSync = null;
  let turnTimeoutSec = 0;
  let activeTurnPlayerId = null;
  let lastTickSecond = -1;
  let sliderMeta = { canRaise: false, min: 0, max: 0, step: 1 };
  let dialogResolve = null;

  // Theme init
  const savedTheme = window.localStorage.getItem("poker_table_theme");
  if (savedTheme && THEMES.includes(savedTheme)) {
    document.body.setAttribute("data-theme", savedTheme);
  }
  sfxBtn.textContent = SFX && SFX.isEnabled() ? "🔔" : "🔕";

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

  function escapeHtml(str) {
    return String(str || "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
    }[ch]));
  }

  function openDialog({ title, desc, withInput = false, defaultValue = "", confirmText = "确定" }) {
    return new Promise((resolve) => {
      dialogTitle.textContent = title;
      dialogDesc.textContent = desc;
      dialogConfirm.textContent = confirmText;
      dialogInputWrap.classList.toggle("hidden", !withInput);
      dialogInput.value = defaultValue;
      dialogModal.classList.remove("hidden");
      if (withInput) setTimeout(() => dialogInput.focus(), 40);
      dialogResolve = resolve;
    });
  }

  dialogCancel.addEventListener("click", () => {
    dialogModal.classList.add("hidden");
    if (dialogResolve) dialogResolve({ confirmed: false });
    dialogResolve = null;
  });

  dialogConfirm.addEventListener("click", () => {
    dialogModal.classList.add("hidden");
    if (dialogResolve) dialogResolve({ confirmed: true, value: dialogInput.value });
    dialogResolve = null;
  });

  // Voice Engine Init
  const voiceEngine = new window.PokerVoiceEngine({
    socket,
    roomCode,
    playerId,
    onToast: showToast,
    onSpeakingChange: (pid, speaking, muted) => {
      const seatNode = seatsLayer.querySelector(`.seat-node[data-player-id="${pid}"]`);
      if (!seatNode) return;
      seatNode.classList.toggle("voice-speaking", speaking);
      const badge = seatNode.querySelector(".seat-mic-badge");
      if (badge) {
        badge.classList.toggle("live", !muted);
        badge.classList.toggle("muted", muted);
        badge.textContent = muted ? "🔇" : "🎙️";
      }
    },
  });

  function safeEmit(event, payload) {
    if (!socket) return;
    socket.emit(event, payload);
  }

  function clamp(v, min, max) {
    return Math.max(min, Math.min(max, v));
  }

  function cardNode(cardValue, { animate = false, backIntro = false, isWinning = false, isRabbit = false } = {}) {
    if (cardValue === "hidden") {
      const hidden = document.createElement("div");
      hidden.className = "hidden-card";
      if (animate) hidden.classList.add("card-reveal");
      if (backIntro) hidden.classList.add("card-back-intro");
      return hidden;
    }
    const wrapper = document.createElement("div");
    wrapper.className = "playing-card";
    if (animate) wrapper.classList.add("card-reveal");
    if (isWinning) wrapper.classList.add("winning-card");
    if (isRabbit) wrapper.classList.add("rabbit-card");
    const img = document.createElement("img");
    img.src = `${BASE}/static/${cardValue}`;
    img.alt = cardValue;
    img.draggable = false;
    wrapper.appendChild(img);
    return wrapper;
  }

  function shouldAnimateReveal(zone, handKey, index, prevCard, nextCard) {
    if (!nextCard || nextCard === "hidden") return false;
    if (prevCard && prevCard !== "hidden" && prevCard === nextCard) return false;
    const key = `${handKey}:${zone}:${index}:${nextCard}`;
    if (revealedCardKeys.has(key)) return false;
    revealedCardKeys.add(key);
    return true;
  }

  function clearBoardTimers() {
    for (const t of boardTimers) clearTimeout(t);
    boardTimers = [];
  }

  function renderCommunity(state, prevState) {
    const cards = state.community_cards || [];
    const rabbitCards = state.rabbit_cards || [];
    const winningSet = new Set(state.winning_cards || []);
    const prevCards = (prevState && prevState.community_cards) || [];
    const handKey = String(state.hand_number || 0);
    const sig = `${handKey}|${cards.join(",")}|R:${rabbitCards.join(",")}|W:${state.winning_cards ? state.winning_cards.join(",") : ""}`;

    if (boardAnimActive && boardAnimSig === sig) return;
    clearBoardTimers();

    const displayItems = [];
    const pendingIndexes = [];
    const runoutStart = Number.isFinite(Number(state.runout_start_board_count)) ? Number(state.runout_start_board_count) : null;

    for (let i = 0; i < cards.length; i += 1) {
      const val = cards[i];
      const preRunout = runoutStart !== null && runoutStart >= 0 && i < runoutStart && !prevCards[i];
      const animate = !!prevState && !preRunout && shouldAnimateReveal("board", handKey, i, prevCards[i], val);
      displayItems.push({ val, phase: animate ? "queued" : "front", isRabbit: false });
      if (animate) pendingIndexes.push(i);
    }

    for (let j = 0; j < rabbitCards.length; j += 1) {
      const val = rabbitCards[j];
      const idx = cards.length + j;
      const prevRabbit = (prevState && prevState.rabbit_cards) || [];
      const animate = !!prevState && shouldAnimateReveal("rabbit", handKey, idx, prevRabbit[j], val);
      displayItems.push({ val, phase: "front", isRabbit: true, animateNow: animate });
    }

    const paint = (flipIdx = -1, backIdx = -1) => {
      communityEl.innerHTML = "";
      for (let slot = 0; slot < 5; slot += 1) {
        const item = displayItems[slot];
        if (!item) {
          const empty = document.createElement("div");
          empty.className = "card-slot-empty";
          communityEl.appendChild(empty);
        } else if (item.phase === "front") {
          communityEl.appendChild(cardNode(item.val, {
            animate: flipIdx === slot || !!item.animateNow,
            isWinning: !item.isRabbit && winningSet.has(item.val),
            isRabbit: item.isRabbit,
          }));
        } else if (item.phase === "back") {
          communityEl.appendChild(cardNode("hidden", { backIntro: backIdx === slot }));
        } else {
          const empty = document.createElement("div");
          empty.className = "card-slot-empty";
          communityEl.appendChild(empty);
        }
      }
    };

    if (!pendingIndexes.length) {
      boardAnimSig = sig;
      boardAnimActive = false;
      paint();
      return;
    }

    boardAnimSig = sig;
    boardAnimActive = true;
    displayItems[pendingIndexes[0]].phase = "back";
    paint(-1, pendingIndexes[0]);
    if (SFX) SFX.deal();

    let delay = 0;
    const isFlop = prevCards.length === 0 && cards.length === 3 && pendingIndexes.length === 3;
    if (isFlop) {
      for (let k = 1; k < 3; k += 1) {
        const idx = pendingIndexes[k];
        boardTimers.push(setTimeout(() => {
          displayItems[idx].phase = "back";
          paint(-1, idx);
          if (SFX) SFX.deal();
        }, k * 110));
      }
      delay = 360;
      for (let k = 0; k < 3; k += 1) {
        const idx = pendingIndexes[k];
        boardTimers.push(setTimeout(() => {
          displayItems[idx].phase = "front";
          paint(idx, -1);
          if (SFX) SFX.flip();
        }, delay));
        delay += 260;
      }
    } else {
      for (let k = 0; k < pendingIndexes.length; k += 1) {
        const idx = pendingIndexes[k];
        if (k > 0) {
          boardTimers.push(setTimeout(() => {
            displayItems[idx].phase = "back";
            paint(-1, idx);
            if (SFX) SFX.deal();
          }, delay));
        }
        delay += 180;
        boardTimers.push(setTimeout(() => {
          displayItems[idx].phase = "front";
          paint(idx, -1);
          if (SFX) SFX.flip();
        }, delay));
        delay += 340;
      }
    }

    boardTimers.push(setTimeout(() => {
      boardAnimActive = false;
    }, delay + 100));
  }

  function orderPlayersForTable(players) {
    if (!players.length) return [];
    const sorted = [...players].sort((a, b) => a.seat - b.seat);
    const selfIdx = sorted.findIndex((p) => p.is_self);
    if (selfIdx <= 0) return sorted;
    return [...sorted.slice(selfIdx), ...sorted.slice(0, selfIdx)];
  }

  function renderSeats(state, prevState) {
    const ordered = orderPlayersForTable(state.players || []);
    const coords = SEAT_LAYOUTS[Math.min(9, Math.max(1, ordered.length))] || SEAT_LAYOUTS[9];
    const winningSet = new Set(state.winning_cards || []);
    const prevMap = new Map(((prevState && prevState.players) || []).map((p) => [p.id, p]));
    const handKey = String(state.hand_number || 0);

    seatsLayer.innerHTML = "";
    const circumference = 2 * Math.PI * 23;

    ordered.forEach((p, idx) => {
      const [x, y] = coords[idx] || [50, 50];
      const node = document.createElement("div");
      node.className = "seat-node";
      node.dataset.playerId = p.id;
      node.style.left = `${x}%`;
      node.style.top = `${y}%`;

      if (p.is_self) node.classList.add("is-self");
      if (p.folded && state.game_active) node.classList.add("is-folded");
      if (p.is_turn) node.classList.add("is-turn");
      if (p.is_winner) node.classList.add("is-winner");
      if (p.result_dim) node.classList.add("result-dim");
      if (p.voice_speaking) node.classList.add("voice-speaking");

      const prevPlayer = prevMap.get(p.id);
      const prevCards = (prevPlayer && prevPlayer.cards) || [];

      // Cards block
      const cardsWrap = document.createElement("div");
      cardsWrap.className = "seat-cards";
      (p.cards || []).forEach((c, cIdx) => {
        const anim = !!prevState && shouldAnimateReveal(`hole:${p.id}`, handKey, cIdx, prevCards[cIdx], c);
        cardsWrap.appendChild(cardNode(c, {
          animate: anim,
          isWinning: winningSet.has(c),
        }));
      });
      if ((p.cards || []).length) {
        node.appendChild(cardsWrap);
      }

      if (p.hand_rank_zh && !state.game_active) {
        const hr = document.createElement("div");
        hr.className = "seat-hand-rank";
        hr.textContent = p.hand_rank_zh;
        node.appendChild(hr);
      }

      // Main seat card
      const card = document.createElement("div");
      card.className = "seat-card";
      const micBadgeHtml = p.voice_joined
        ? `<div class="seat-mic-badge ${p.voice_muted ? "muted" : "live"}">${p.voice_muted ? "🔇" : "🎙️"}</div>`
        : "";
      const dealerHtml = p.is_dealer ? `<div class="dealer-chip" title="庄家 BTN">D</div>` : "";
      const turnSvgHtml = p.is_turn && state.turn_timeout > 0
        ? `<svg class="turn-ring-svg" viewBox="0 0 52 52"><circle class="turn-ring-circle" cx="26" cy="26" r="23" stroke-dasharray="${circumference}" stroke-dashoffset="0"></circle></svg>`
        : "";

      const posTagHtml = p.position ? `<span class="pos-tag">${escapeHtml(p.position)}</span>` : "";
      const hostIcon = p.is_host ? "👑" : "";
      const botIcon = p.is_bot ? "🤖" : "";
      const offlineTag = !p.connected ? " (离线)" : "";

      card.innerHTML = `
        <div class="seat-avatar-wrap">
          ${turnSvgHtml}
          <div class="seat-avatar" style="background: linear-gradient(135deg, ${p.avatar_color || "#1f8f63"}, #0b1f16);">
            ${escapeHtml(p.avatar || "🃏")}
          </div>
          ${dealerHtml}
          ${micBadgeHtml}
        </div>
        <div class="seat-info">
          <div class="seat-name-row">
            <span class="seat-name" title="${escapeHtml(p.name)}">${hostIcon}${botIcon}${escapeHtml(p.name)}${offlineTag}</span>
            ${posTagHtml}
          </div>
          <div class="seat-chips">🪙 ${p.chips.toLocaleString()}</div>
          <div class="seat-sub-status tone-${escapeHtml(p.status_tone || "neutral")}">${escapeHtml(p.status_label || "")}</div>
        </div>
      `;

      if (!p.is_self) {
        card.addEventListener("click", (ev) => {
          ev.stopPropagation();
          openSeatMenu(p, card, state);
        });
      }

      node.appendChild(card);

      // Current round bet chip pill
      if (p.current_bet > 0) {
        const betPill = document.createElement("div");
        betPill.className = "seat-bet-pill";
        betPill.textContent = `🪙 ${p.current_bet}`;
        node.appendChild(betPill);
      }

      seatsLayer.appendChild(node);
    });
  }

  function openSeatMenu(targetPlayer, anchorEl, state) {
    const viewerIsHost = !!state.controls.viewer_is_host;
    const isMuted = voiceEngine.isPeerMuted(targetPlayer.id);

    const propsHtml = Object.entries(PROP_META).map(([key, info]) => `
      <button type="button" class="prop-btn" data-prop="${key}">
        <span>${info.emoji}</span><span>${info.label}</span>
      </button>
    `).join("");

    const actions = [];
    if (targetPlayer.voice_joined) {
      actions.push(`<button type="button" data-seat-act="mute">${isMuted ? "🔊 取消屏蔽TA的语音" : "🔇 屏蔽TA的语音"}</button>`);
    }
    if (!state.game_active) {
      actions.push(`<button type="button" data-seat-act="gift">🎁 赠送筹码给TA</button>`);
      if (viewerIsHost) {
        if (!targetPlayer.is_bot) {
          actions.push(`<button type="button" data-seat-act="transfer">👑 转让房主权限</button>`);
        }
        actions.push(`<button type="button" data-seat-act="kick" class="danger">🚫 移出房间</button>`);
      }
    }

    seatMenuPopover.innerHTML = `
      <div class="seat-menu-header">${escapeHtml(targetPlayer.avatar)} ${escapeHtml(targetPlayer.name)}</div>
      <div class="prop-grid">${propsHtml}</div>
      ${actions.length ? `<div class="seat-menu-actions">${actions.join("")}</div>` : ""}
    `;

    const rect = anchorEl.getBoundingClientRect();
    seatMenuPopover.classList.remove("hidden");
    const popW = seatMenuPopover.offsetWidth || 230;
    const popH = seatMenuPopover.offsetHeight || 220;
    const left = clamp(rect.left + rect.width / 2 - popW / 2, 10, window.innerWidth - popW - 10);
    const top = rect.bottom + popH + 12 < window.innerHeight ? rect.bottom + 8 : Math.max(60, rect.top - popH - 8);
    seatMenuPopover.style.left = `${left}px`;
    seatMenuPopover.style.top = `${top}px`;

    seatMenuPopover.querySelectorAll(".prop-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        safeEmit("throw_prop", {
          room_code: roomCode,
          player_id: playerId,
          target_player_id: targetPlayer.id,
          prop: btn.dataset.prop,
        });
        seatMenuPopover.classList.add("hidden");
      });
    });

    seatMenuPopover.querySelectorAll("button[data-seat-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const act = btn.dataset.seatAct;
        seatMenuPopover.classList.add("hidden");
        if (act === "mute") {
          const nowMuted = voiceEngine.toggleMutePeer(targetPlayer.id);
          showToast(nowMuted ? `已屏蔽 ${targetPlayer.name} 的语音` : `已恢复 ${targetPlayer.name} 的语音`, "info");
        } else if (act === "gift") {
          const res = await openDialog({
            title: `赠送筹码给 ${targetPlayer.name}`,
            desc: "输入要赠送的筹码数量：",
            withInput: true,
            defaultValue: String(Math.min(200, state.big_blind * 10)),
            confirmText: "确认赠送",
          });
          if (res.confirmed) {
            const amt = Math.floor(Number(res.value));
            if (!Number.isFinite(amt) || amt <= 0) {
              showToast("请输入有效的正整数金额", "error");
              return;
            }
            safeEmit("gift_chips", {
              room_code: roomCode,
              player_id: playerId,
              to_player_id: targetPlayer.id,
              amount: amt,
            });
          }
        } else if (act === "transfer") {
          const res = await openDialog({
            title: "转让房主权限",
            desc: `确定将房主权限转让给「${targetPlayer.name}」吗？`,
            confirmText: "确认转让",
          });
          if (res.confirmed) {
            safeEmit("transfer_host", {
              room_code: roomCode,
              player_id: playerId,
              target_player_id: targetPlayer.id,
            });
          }
        } else if (act === "kick") {
          const res = await openDialog({
            title: "移出玩家",
            desc: `确定将「${targetPlayer.name}」移出当前房间吗？`,
            confirmText: "确认移出",
          });
          if (res.confirmed) {
            safeEmit("kick_player", {
              room_code: roomCode,
              player_id: playerId,
              target_player_id: targetPlayer.id,
            });
          }
        }
      });
    });
  }

  function renderControls(state) {
    const me = (state.players || []).find((p) => p.is_self);
    const c = state.controls || {};

    // Host buttons
    addBotTopBtn.classList.toggle("hidden", !c.can_add_bot);
    addBotDockBtn.classList.toggle("hidden", !c.can_add_bot);
    roomSettingsBtn.classList.toggle("hidden", !(c.viewer_is_host && !state.game_active));

    // Hand strength pill
    if (state.my_hand_strength) {
      myStrengthPill.classList.remove("hidden");
      myStrengthText.textContent = state.my_hand_strength;
    } else {
      myStrengthPill.classList.add("hidden");
    }

    if (!state.game_active) {
      waitingControls.classList.remove("hidden");
      actionControls.classList.add("hidden");
      watchingBar.classList.add("hidden");

      readyBtn.classList.toggle("hidden", !c.can_ready);
      readyBtn.textContent = me && me.ready ? "取消准备" : "准备开局";
      rebuyBtn.classList.toggle("hidden", !c.can_rebuy);
      showHandBtn.classList.toggle("hidden", !c.can_show_hand);
      rabbitBtn.classList.toggle("hidden", !c.can_rabbit_hunt);
      return;
    }

    waitingControls.classList.add("hidden");

    if (!c.can_act) {
      actionControls.classList.add("hidden");
      watchingBar.classList.remove("hidden");
      watchingText.textContent = state.status_message || "等待其他牌手行动...";
      return;
    }

    watchingBar.classList.add("hidden");
    actionControls.classList.remove("hidden");

    const checkBtn = actionControls.querySelector("button[data-action='check']");
    const foldBtn = actionControls.querySelector("button[data-action='fold']");
    const callBtn = actionControls.querySelector("button[data-action='call']");

    const requiredCall = Number(c.required_call || 0);
    const callAmount = Number(c.call_amount || requiredCall);
    const callIsAllIn = !!c.call_is_all_in;
    const minRaise = Number(c.min_raise_to || 0);
    const maxRaise = Number(c.max_raise_to || 0);
    const currentBet = Number(state.current_bet || 0);
    const bb = Math.max(1, Number(state.big_blind || 1));

    checkBtn.classList.toggle("hidden", requiredCall !== 0);
    callBtn.classList.toggle("hidden", requiredCall === 0);
    foldBtn.disabled = false;

    if (requiredCall > 0) {
      callBtn.innerHTML = callIsAllIn
        ? `全下跟注 ${callAmount} <kbd>C</kbd>`
        : `跟注 ${callAmount} <kbd>C</kbd>`;
    }

    const canRaise = maxRaise > currentBet;
    const effectiveMin = canRaise ? Math.min(minRaise, maxRaise) : 0;
    sliderMeta = { canRaise, min: effectiveMin, max: maxRaise, step: bb };

    raiseSlider.disabled = !canRaise;
    raiseAmount.disabled = !canRaise;
    raiseBtn.disabled = !canRaise;
    raiseMinus.disabled = !canRaise;
    raisePlus.disabled = !canRaise;

    if (canRaise) {
      raiseSlider.min = String(effectiveMin);
      raiseSlider.max = String(maxRaise);
      raiseSlider.step = String(bb);
      const curVal = Number(raiseAmount.value);
      const nextVal = Number.isFinite(curVal) && curVal >= effectiveMin && curVal <= maxRaise ? curVal : effectiveMin;
      syncRaiseValue(nextVal);
    } else {
      raiseSlider.min = "0";
      raiseSlider.max = "0";
      raiseSlider.value = "0";
      raiseAmount.value = "";
      raiseBtn.innerHTML = `不可加注`;
      raiseBtn.classList.remove("is-allin");
    }

    // Pot presets
    const pot = Number(state.pot || 0);
    potPresets.querySelectorAll(".pot-preset-btn").forEach((btn) => {
      btn.disabled = !canRaise;
      if (!canRaise) return;
      const preset = btn.dataset.preset;
      let target = effectiveMin;
      if (preset === "allin") {
        target = maxRaise;
      } else if (preset !== "min") {
        const frac = Number(preset);
        target = clamp(Math.round((currentBet + pot * frac) / bb) * bb, effectiveMin, maxRaise);
      }
      btn.dataset.target = String(target);
    });
  }

  function syncRaiseValue(val) {
    if (!sliderMeta.canRaise) return;
    const clamped = clamp(Math.round(val), sliderMeta.min, sliderMeta.max);
    raiseSlider.value = String(clamped);
    raiseAmount.value = String(clamped);
    const isAllIn = clamped >= sliderMeta.max;
    raiseBtn.classList.toggle("is-allin", isAllIn);
    const label = isAllIn ? `ALL-IN ${clamped}` : (lastState && lastState.current_bet === 0 ? `下注 ${clamped}` : `加注到 ${clamped}`);
    raiseBtn.innerHTML = `${label} <kbd>R</kbd>`;
  }

  function renderLogAndChat(state) {
    // Action Log
    actionLogListEl.innerHTML = "";
    for (const item of state.action_log || []) {
      const div = document.createElement("div");
      div.className = `log-item ${item.kind || "info"}`;
      div.textContent = item.text;
      actionLogListEl.appendChild(div);
    }
    actionLogListEl.scrollTop = actionLogListEl.scrollHeight;

    // Seed initial chat history once
    if (renderedChatIds.size === 0 && Array.isArray(state.chat_history)) {
      for (const msg of state.chat_history) {
        appendChatMessage(msg, false);
      }
    }
  }

  function appendChatMessage(msg, withDanmaku = true) {
    if (!msg || renderedChatIds.has(msg.id)) return;
    renderedChatIds.add(msg.id);

    const item = document.createElement("div");
    item.className = `chat-item ${msg.player_id === playerId ? "mine" : ""}`;
    item.innerHTML = `
      <div class="chat-author">${escapeHtml(msg.avatar || "🃏")} ${escapeHtml(msg.player_name)}</div>
      <div>${escapeHtml(msg.text)}</div>
    `;
    chatMessagesEl.appendChild(item);
    chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;

    if (chatDrawer.classList.contains("hidden") && msg.player_id !== playerId) {
      chatUnreadDot.classList.remove("hidden");
    }

    if (withDanmaku && danmakuToggle.checked) {
      spawnDanmaku(`${msg.avatar || ""} ${msg.player_name}: ${msg.text}`);
    }
  }

  function spawnDanmaku(text) {
    const el = document.createElement("div");
    el.className = "danmaku-item";
    el.textContent = text;
    el.style.top = `${8 + Math.random() * 55}%`;
    danmakuLayer.appendChild(el);
    setTimeout(() => el.remove(), 7800);
  }

  function spawnSeatEmote(pid, emote, label) {
    const seatNode = seatsLayer.querySelector(`.seat-node[data-player-id="${pid}"]`);
    if (!seatNode) return;
    const old = seatNode.querySelector(".seat-emote-bubble");
    if (old) old.remove();
    const bubble = document.createElement("div");
    bubble.className = "seat-emote-bubble";
    bubble.textContent = `${emote || ""} ${label || ""}`.trim();
    seatNode.appendChild(bubble);
    setTimeout(() => bubble.remove(), 2900);
    if (SFX) SFX.pop();
  }

  function animateThrowProp(fromId, toId, prop) {
    const meta = PROP_META[prop] || PROP_META.tomato;
    const fromEl = seatsLayer.querySelector(`.seat-node[data-player-id="${fromId}"] .seat-avatar`);
    const toEl = seatsLayer.querySelector(`.seat-node[data-player-id="${toId}"] .seat-avatar`);
    if (!toEl) return;

    const toRect = toEl.getBoundingClientRect();
    const fromRect = fromEl
      ? fromEl.getBoundingClientRect()
      : { left: window.innerWidth / 2, top: window.innerHeight - 80, width: 20, height: 20 };

    const startX = fromRect.left + fromRect.width / 2;
    const startY = fromRect.top + fromRect.height / 2;
    const endX = toRect.left + toRect.width / 2;
    const endY = toRect.top + toRect.height / 2;

    const projectile = document.createElement("div");
    projectile.className = "flying-prop";
    projectile.textContent = meta.emoji;
    projectile.style.left = `${startX}px`;
    projectile.style.top = `${startY}px`;
    projectile.style.transform = "translate(-50%, -50%) scale(0.8) rotate(0deg)";
    throwLayer.appendChild(projectile);

    requestAnimationFrame(() => {
      projectile.style.left = `${endX}px`;
      projectile.style.top = `${endY}px`;
      projectile.style.transform = "translate(-50%, -50%) scale(1.25) rotate(360deg)";
    });

    setTimeout(() => {
      projectile.remove();
      const burst = document.createElement("div");
      burst.className = "prop-burst";
      burst.textContent = meta.burst;
      burst.style.left = `${endX}px`;
      burst.style.top = `${endY}px`;
      throwLayer.appendChild(burst);
      if (SFX) SFX.propHit(prop);
      setTimeout(() => burst.remove(), 780);
    }, 620);
  }

  function renderStatsModal(state) {
    if (!state) return;
    const sorted = [...(state.players || [])].sort((a, b) => (b.stats?.net_profit || 0) - (a.stats?.net_profit || 0));
    statsTbody.innerHTML = sorted.map((p) => {
      const st = p.stats || {};
      const profit = Number(st.net_profit || 0);
      const profitCls = profit > 0 ? "profit-pos" : (profit < 0 ? "profit-neg" : "");
      const profitTxt = profit > 0 ? `+${profit}` : String(profit);
      return `
        <tr>
          <td>${escapeHtml(p.avatar)} <strong>${escapeHtml(p.name)}</strong>${p.is_self ? " (你)" : ""}</td>
          <td>${p.chips.toLocaleString()}</td>
          <td>${(st.total_buyin || 0).toLocaleString()}${st.rebuy_count ? ` (${st.rebuy_count}次补码)` : ""}</td>
          <td class="${profitCls}">${profitTxt}</td>
          <td>${st.hands_won || 0} / ${st.hands_played || 0}</td>
          <td>${(st.biggest_pot || 0).toLocaleString()}</td>
        </tr>
      `;
    }).join("");
  }

  function detectAudioEvents(state, prevState) {
    if (!prevState || !SFX) return;

    // Hand just started
    if (state.game_active && !prevState.game_active) {
      SFX.deal();
      return;
    }

    // Pot grew -> chip sound or all-in
    if (state.game_active && state.pot > prevState.pot) {
      const anyNewAllIn = state.players.some((p) => {
        const old = prevState.players.find((o) => o.id === p.id);
        return p.all_in && (!old || !old.all_in);
      });
      if (anyNewAllIn) SFX.allIn();
      else SFX.chip();
    } else if (state.game_active) {
      // Check / fold detection
      for (const p of state.players) {
        const old = prevState.players.find((o) => o.id === p.id);
        if (!old) continue;
        if (p.folded && !old.folded) { SFX.fold(); break; }
        if (p.last_action === "check" && old.last_action !== "check") { SFX.check(); break; }
      }
    }

    // Became my turn
    if (state.controls.can_act && !prevState.controls.can_act) {
      SFX.turn();
    }

    // Hand just finished
    if (!state.game_active && prevState.game_active && state.last_result) {
      const me = state.players.find((p) => p.is_self);
      if (me && me.is_winner) {
        SFX.win();
        if (window.launchConfetti) {
          window.launchConfetti(state.last_pot_won >= state.big_blind * 15 ? 120 : 70);
        }
      } else {
        SFX.chip();
      }
    }
  }

  function renderState(state) {
    const prevState = lastState;
    const handKey = String(state.hand_number || 0);
    if (handKey !== revealHandKey) {
      revealHandKey = handKey;
      revealedCardKeys.clear();
    }

    hudRoomName.textContent = state.room_name || "德州牌桌";
    hudBlinds.textContent = `盲注 ${Math.max(1, Math.floor(state.big_blind / 2))}/${state.big_blind} · ${state.player_count}/${state.max_players}人`;
    phaseBadge.textContent = PHASE_ZH[state.phase] || state.phase;
    potValueEl.textContent = Number(state.pot || 0).toLocaleString();

    if (state.hand_number > 0) {
      handNumPill.textContent = `第 ${state.hand_number} 局`;
      handNumPill.classList.remove("hidden");
    } else {
      handNumPill.classList.add("hidden");
    }

    statusBanner.textContent = state.status_message || "";
    if (state.last_result && !state.game_active) {
      resultBanner.textContent = `🏆 ${state.last_result}`;
      resultBanner.classList.remove("hidden");
    } else {
      resultBanner.classList.add("hidden");
    }

    // Turn timer sync
    turnTimeoutSec = Number(state.turn_timeout || 0);
    turnRemainingAtSync = state.turn_remaining !== null && state.turn_remaining !== undefined
      ? Number(state.turn_remaining)
      : null;
    turnSyncAt = Date.now();
    const turnP = (state.players || []).find((p) => p.is_turn);
    activeTurnPlayerId = turnP ? turnP.id : null;
    lastTickSecond = -1;

    renderCommunity(state, prevState);
    renderSeats(state, prevState);
    renderControls(state);
    renderLogAndChat(state);
    voiceEngine.syncRoomVoicePeers(state.voice_peers || []);
    detectAudioEvents(state, prevState);

    if (!document.getElementById("stats-modal").classList.contains("hidden")) {
      renderStatsModal(state);
    }

    lastState = state;
  }

  // Smooth countdown ring updater
  setInterval(() => {
    if (!lastState || !lastState.game_active || !activeTurnPlayerId || turnTimeoutSec <= 0 || turnRemainingAtSync === null) {
      return;
    }
    const elapsed = (Date.now() - turnSyncAt) / 1000;
    const rem = Math.max(0, turnRemainingAtSync - elapsed);
    const frac = clamp(rem / turnTimeoutSec, 0, 1);
    const circle = seatsLayer.querySelector(`.seat-node[data-player-id="${activeTurnPlayerId}"] .turn-ring-circle`);
    if (circle) {
      const circumference = 2 * Math.PI * 23;
      circle.setAttribute("stroke-dashoffset", String(circumference * (1 - frac)));
      circle.classList.toggle("urgent", rem <= 6);
    }
    if (activeTurnPlayerId === playerId && rem <= 5 && rem > 0) {
      const sec = Math.ceil(rem);
      if (sec !== lastTickSecond) {
        lastTickSecond = sec;
        if (SFX) SFX.tick();
      }
    }
  }, 200);

  // ==================== Event Listeners ====================

  copyRoomCodeBtn.addEventListener("click", async () => {
    const inviteUrl = `${window.location.origin}${BASE}/?join=${roomCode}`;
    const copyText = `邀请你加入德州扑克语音局！房间码：${roomCode}\n直达链接：${inviteUrl}`;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(copyText);
      } else {
        const ta = document.createElement("textarea");
        ta.value = copyText;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(`已复制房间码 ${roomCode} 与邀请链接！`, "success");
    } catch (_) {
      showToast(`房间码：${roomCode}`, "info");
    }
  });

  leaveBtn.addEventListener("click", async () => {
    const res = await openDialog({
      title: "退出当前牌桌",
      desc: lastState && lastState.game_active
        ? "当前牌局正在进行中，退出将自动弃牌并离开房间，确定吗？"
        : "确定要离开当前房间返回大厅吗？",
      confirmText: "确认退出",
    });
    if (!res.confirmed) return;
    voiceEngine.leave();
    safeEmit("leave_room", { room_code: roomCode, player_id: playerId });
    if (!socket) location.href = `${BASE}/`;
  });

  readyBtn.addEventListener("click", () => {
    safeEmit("toggle_ready", { room_code: roomCode, player_id: playerId });
  });

  rebuyBtn.addEventListener("click", () => {
    safeEmit("rebuy_chips", { room_code: roomCode, player_id: playerId });
    showToast("正在补充筹码...", "success");
  });

  showHandBtn.addEventListener("click", () => {
    safeEmit("show_my_hand", { room_code: roomCode, player_id: playerId });
  });

  rabbitBtn.addEventListener("click", () => {
    safeEmit("rabbit_hunt", { room_code: roomCode, player_id: playerId });
    if (SFX) SFX.flip();
  });

  const handleAddBot = () => {
    safeEmit("add_bot", { room_code: roomCode, player_id: playerId });
  };
  addBotTopBtn.addEventListener("click", handleAddBot);
  addBotDockBtn.addEventListener("click", handleAddBot);

  // Betting actions
  actionControls.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn || btn.disabled) return;
    const action = btn.dataset.action;
    if (action === "raise") {
      const amt = Math.floor(Number(raiseAmount.value || raiseSlider.value));
      if (!Number.isFinite(amt) || amt <= 0) {
        showToast("请输入有效的加注金额", "error");
        return;
      }
      safeEmit("player_action", { room_code: roomCode, player_id: playerId, action: "raise", amount: amt });
    } else {
      safeEmit("player_action", { room_code: roomCode, player_id: playerId, action });
    }
  });

  potPresets.addEventListener("click", (e) => {
    const btn = e.target.closest(".pot-preset-btn");
    if (!btn || btn.disabled) return;
    const target = Number(btn.dataset.target);
    if (Number.isFinite(target) && target > 0) {
      syncRaiseValue(target);
      if (SFX) SFX.chip();
    }
  });

  raiseSlider.addEventListener("input", () => syncRaiseValue(Number(raiseSlider.value)));
  raiseAmount.addEventListener("input", () => {
    const v = Number(raiseAmount.value);
    if (Number.isFinite(v) && sliderMeta.canRaise) {
      raiseSlider.value = String(clamp(v, sliderMeta.min, sliderMeta.max));
      const isAllIn = v >= sliderMeta.max;
      raiseBtn.classList.toggle("is-allin", isAllIn);
      raiseBtn.innerHTML = `${isAllIn ? "ALL-IN" : "加注到"} ${Math.floor(v)} <kbd>R</kbd>`;
    }
  });

  raiseMinus.addEventListener("click", () => syncRaiseValue(Number(raiseAmount.value || sliderMeta.min) - sliderMeta.step));
  raisePlus.addEventListener("click", () => syncRaiseValue(Number(raiseAmount.value || sliderMeta.min) + sliderMeta.step));

  // Emotes
  emoteToggleBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    emotePopover.classList.toggle("hidden");
  });

  emotePopover.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-emote]");
    if (!btn) return;
    safeEmit("send_emote", {
      room_code: roomCode,
      player_id: playerId,
      emote: btn.dataset.emote,
      label: btn.dataset.label,
    });
    emotePopover.classList.add("hidden");
  });

  // Theme & SFX
  themeBtn.addEventListener("click", () => {
    const cur = document.body.getAttribute("data-theme") || "emerald";
    const next = THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length];
    document.body.setAttribute("data-theme", next);
    try { window.localStorage.setItem("poker_table_theme", next); } catch (_) {}
    showToast(`已切换牌桌主题：${THEME_NAMES[next]}`, "info");
  });

  sfxBtn.addEventListener("click", () => {
    if (!SFX) return;
    const on = SFX.toggle();
    sfxBtn.textContent = on ? "🔔" : "🔕";
    showToast(on ? "已开启牌桌音效" : "已静音牌桌音效", "info");
  });

  // Modals
  statsBtn.addEventListener("click", () => {
    renderStatsModal(lastState);
    document.getElementById("stats-modal").classList.remove("hidden");
  });

  guideBtn.addEventListener("click", () => {
    document.getElementById("guide-modal").classList.remove("hidden");
  });

  roomSettingsBtn.addEventListener("click", () => {
    if (!lastState) return;
    document.getElementById("setting-bb").value = lastState.big_blind;
    document.getElementById("setting-timeout").value = String(lastState.turn_timeout);
    document.getElementById("setting-rebuy").checked = !!lastState.allow_rebuy;
    document.getElementById("setting-public").checked = !!lastState.is_public;
    document.getElementById("settings-modal").classList.remove("hidden");
  });

  settingsForm.addEventListener("submit", (e) => {
    e.preventDefault();
    safeEmit("update_room_settings", {
      room_code: roomCode,
      player_id: playerId,
      big_blind: Number(document.getElementById("setting-bb").value),
      turn_timeout: Number(document.getElementById("setting-timeout").value),
      allow_rebuy: document.getElementById("setting-rebuy").checked,
      is_public: document.getElementById("setting-public").checked,
    });
    document.getElementById("settings-modal").classList.add("hidden");
    showToast("牌桌设置已更新", "success");
  });

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById(btn.dataset.closeModal).classList.add("hidden");
    });
  });

  // Chat Drawer
  chatToggleBtn.addEventListener("click", () => {
    chatDrawer.classList.toggle("hidden");
    if (!chatDrawer.classList.contains("hidden")) {
      chatUnreadDot.classList.add("hidden");
    }
  });
  chatCloseBtn.addEventListener("click", () => chatDrawer.classList.add("hidden"));

  drawerTabChat.addEventListener("click", () => {
    drawerTabChat.classList.add("active");
    drawerTabLog.classList.remove("active");
    chatPanel.classList.remove("hidden");
    logPanel.classList.add("hidden");
  });
  drawerTabLog.addEventListener("click", () => {
    drawerTabLog.classList.add("active");
    drawerTabChat.classList.remove("active");
    logPanel.classList.remove("hidden");
    chatPanel.classList.add("hidden");
  });

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;
    safeEmit("send_chat", { room_code: roomCode, player_id: playerId, text });
    chatInput.value = "";
  });

  // Close popovers on outside click
  document.addEventListener("click", (e) => {
    if (!emotePopover.contains(e.target) && e.target !== emoteToggleBtn) {
      emotePopover.classList.add("hidden");
    }
    if (!seatMenuPopover.contains(e.target)) {
      seatMenuPopover.classList.add("hidden");
    }
    const vp = document.getElementById("voice-popover");
    const vbtn = document.getElementById("voice-settings-btn");
    if (vp && !vp.contains(e.target) && e.target !== vbtn) {
      vp.classList.add("hidden");
    }
  });

  // Desktop Keyboard Shortcuts
  let spacePttDown = false;
  document.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;

    if (e.code === "Space" && voiceEngine.joined && voiceEngine.pttMode) {
      e.preventDefault();
      if (!spacePttDown) {
        spacePttDown = true;
        voiceEngine.setMuted(false);
        document.getElementById("ptt-hold-btn")?.classList.add("active-talk");
      }
      return;
    }

    const key = e.key.toLowerCase();
    if (key === "m") {
      voiceEngine.handleMainClick();
      return;
    }

    if (!lastState || !lastState.controls || !lastState.controls.can_act) return;
    if (key === "f") {
      safeEmit("player_action", { room_code: roomCode, player_id: playerId, action: "fold" });
    } else if (key === "c") {
      const act = lastState.controls.required_call === 0 ? "check" : "call";
      safeEmit("player_action", { room_code: roomCode, player_id: playerId, action: act });
    } else if (key === "r" && sliderMeta.canRaise) {
      const amt = Math.floor(Number(raiseAmount.value || raiseSlider.value));
      if (amt > 0) {
        safeEmit("player_action", { room_code: roomCode, player_id: playerId, action: "raise", amount: amt });
      }
    }
  });

  document.addEventListener("keyup", (e) => {
    if (e.code === "Space" && spacePttDown) {
      spacePttDown = false;
      if (voiceEngine.joined && voiceEngine.pttMode) {
        voiceEngine.setMuted(true);
        document.getElementById("ptt-hold-btn")?.classList.remove("active-talk");
      }
    }
  });

  // ==================== Socket Events ====================
  if (socket) {
    socket.on("connect", () => {
      safeEmit("attach_player", { room_code: roomCode, player_id: playerId });
    });

    socket.on("state_update", (state) => {
      renderState(state);
    });

    socket.on("chat_message", (msg) => {
      appendChatMessage(msg, true);
    });

    socket.on("table_emote", (data) => {
      if (!data) return;
      spawnSeatEmote(data.player_id, data.emote, data.label);
    });

    socket.on("table_throw", (data) => {
      if (!data) return;
      animateThrowProp(data.from_id, data.to_id, data.prop);
    });

    socket.on("action_error", (payload) => {
      showToast((payload && payload.message) || "操作失败", "error");
    });

    socket.on("kicked", (payload) => {
      voiceEngine.leave();
      showToast((payload && payload.message) || "你已被房主移出房间", "error");
      setTimeout(() => { location.href = `${BASE}/`; }, 900);
    });

    socket.on("connect_error", () => {
      statusBanner.textContent = "实时连接中断，正在自动重连...";
    });

    socket.on("left_room", () => {
      location.href = `${BASE}/`;
    });
  } else {
    statusBanner.textContent = "实时引擎未就绪，切换到轮询模式";
  }

  async function fetchStateOnce() {
    try {
      const resp = await fetch(
        `${BASE}/api/room_state?room_code=${encodeURIComponent(roomCode)}&player_id=${encodeURIComponent(playerId)}`
      );
      const data = await resp.json();
      if (resp.ok && data.ok && data.state) {
        renderState(data.state);
      }
    } catch (_) {
      // ignore
    }
  }

  fetchStateOnce();
})();
