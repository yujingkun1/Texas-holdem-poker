(() => {
  const ICE_SERVERS = [
    { urls: "stun:stun.qq.com:3478" },
    { urls: "stun:stun.miwifi.com:3478" },
    { urls: "stun:stun.cloudflare.com:3478" },
    { urls: "stun:stun.l.google.com:19302" },
  ];

  class PokerVoiceEngine {
    constructor({ socket, roomCode, playerId, onToast, onSpeakingChange, onPeersChange }) {
      this.socket = socket;
      this.roomCode = roomCode;
      this.playerId = playerId;
      this.onToast = onToast || (() => {});
      this.onSpeakingChange = onSpeakingChange || (() => {});
      this.onPeersChange = onPeersChange || (() => {});

      this.joined = false;
      this.muted = true;
      this.deafened = false;
      this.pttMode = false;
      this.mode = "webrtc"; // 'webrtc' | 'relay'
      this.isSpeaking = false;

      this.localStream = null;
      this.audioCtx = null;
      this.localAnalyser = null;
      this.levelRaf = null;
      this.lastSpeakingEmit = 0;

      // WebRTC peers: peerId -> { pc, audioEl, stream, analyser, mutedByMe, name, remoteMuted, speaking, state }
      this.peers = new Map();
      this.mutedPeers = new Set();

      // Relay fallback audio capture & playback
      this.relayProcessor = null;
      this.relaySource = null;
      this.relayPlayNextTime = new Map();
      this.relayActivePeers = new Set();

      this._bindUI();
      this._bindSocket();
    }

    _bindUI() {
      this.mainBtn = document.getElementById("voice-main-btn");
      this.mainIco = document.getElementById("voice-main-ico");
      this.mainText = document.getElementById("voice-main-text");
      this.meterBars = document.getElementById("voice-meter-bars");
      this.deafenBtn = document.getElementById("voice-deafen-btn");
      this.settingsBtn = document.getElementById("voice-settings-btn");
      this.popover = document.getElementById("voice-popover");
      this.statusTag = document.getElementById("voice-status-tag");
      this.pttToggle = document.getElementById("ptt-mode-toggle");
      this.pttHoldBtn = document.getElementById("ptt-hold-btn");
      this.modeSelect = document.getElementById("voice-mode-select");
      this.micFill = document.getElementById("mic-level-fill");
      this.peersListEl = document.getElementById("voice-peers-list");
      this.leaveBtn = document.getElementById("voice-leave-btn");
      this.closePopBtn = document.getElementById("voice-close-pop");

      this.mainBtn.addEventListener("click", () => this.handleMainClick());
      this.deafenBtn.addEventListener("click", () => this.toggleDeafen());
      this.settingsBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        this.popover.classList.toggle("hidden");
        this._renderPeersUI();
      });
      this.closePopBtn.addEventListener("click", () => this.popover.classList.add("hidden"));
      this.leaveBtn.addEventListener("click", () => this.leave());

      this.pttToggle.addEventListener("change", () => {
        this.pttMode = this.pttToggle.checked;
        this._syncPttUI();
        if (this.joined && this.pttMode) {
          this.setMuted(true);
          this.onToast("已切换为「按住说话」模式（按住空格键或底部按钮说话）", "info");
        }
      });

      this.modeSelect.addEventListener("change", () => {
        const nextMode = this.modeSelect.value === "relay" ? "relay" : "webrtc";
        this.setMode(nextMode);
      });

      // Push-to-talk mobile & desktop button
      const pttDown = (e) => {
        e.preventDefault();
        if (!this.joined) {
          this.join(false);
          return;
        }
        this.pttHoldBtn.classList.add("active-talk");
        this.setMuted(false);
      };
      const pttUp = (e) => {
        e.preventDefault();
        this.pttHoldBtn.classList.remove("active-talk");
        if (this.joined && this.pttMode) {
          this.setMuted(true);
        }
      };
      this.pttHoldBtn.addEventListener("pointerdown", pttDown);
      this.pttHoldBtn.addEventListener("pointerup", pttUp);
      this.pttHoldBtn.addEventListener("pointerleave", pttUp);
      this.pttHoldBtn.addEventListener("pointercancel", pttUp);
    }

    _bindSocket() {
      if (!this.socket) return;

      this.socket.on("voice_joined_ok", async (data) => {
        const peers = Array.isArray(data.peers) ? data.peers : [];
        for (const p of peers) {
          this._ensurePeerRecord(p.id, p.name, p.muted);
          if (this.mode === "webrtc") {
            await this._initiateOffer(p.id);
          }
        }
        this._renderPeersUI();
      });

      this.socket.on("voice_peer_joined", (data) => {
        if (!data || data.player_id === this.playerId) return;
        this._ensurePeerRecord(data.player_id, data.player_name, data.muted);
        this.onToast(`🎙️ ${data.player_name} 加入了牌桌语音`, "info");
        this._renderPeersUI();
      });

      this.socket.on("voice_peer_left", (data) => {
        if (!data) return;
        this._closePeer(data.player_id);
        this._renderPeersUI();
      });

      this.socket.on("voice_state_update", (data) => {
        if (!data) return;
        const rec = this.peers.get(data.player_id);
        if (rec) {
          rec.remoteMuted = !!data.muted;
          rec.speaking = !!data.speaking;
        }
        this.onSpeakingChange(data.player_id, !!data.speaking, !!data.muted);
        this._renderPeersUI();
      });

      this.socket.on("voice_signal", async (data) => {
        if (!this.joined || !data || data.from_player_id === this.playerId) return;
        const fromId = data.from_player_id;
        this._ensurePeerRecord(fromId, data.from_player_name || "牌友", false);
        try {
          if (data.signal_type === "offer") {
            await this._handleOffer(fromId, data.payload);
          } else if (data.signal_type === "answer") {
            await this._handleAnswer(fromId, data.payload);
          } else if (data.signal_type === "ice") {
            await this._handleIce(fromId, data.payload);
          }
        } catch (err) {
          console.warn("voice_signal error", err);
        }
      });

      this.socket.on("voice_relay_chunk", (data) => {
        if (!this.joined || this.deafened || !data) return;
        const fromId = data.from_player_id;
        if (!fromId || fromId === this.playerId || this.mutedPeers.has(fromId)) return;
        // If WebRTC is already cleanly connected for this peer, ignore relay duplicates
        const rec = this.peers.get(fromId);
        if (rec && rec.pc && rec.pc.iceConnectionState === "connected" && this.mode === "webrtc") {
          return;
        }
        this._playRelayChunk(fromId, data.data, data.sample_rate || 16000);
      });
    }

    async handleMainClick() {
      if (!this.joined) {
        await this.join(this.pttMode);
      } else if (this.pttMode) {
        this.onToast("当前为按住说话模式，按住空格或底部按钮即可说话", "info");
      } else {
        this.setMuted(!this.muted);
      }
    }

    async join(startMuted = false) {
      if (this.joined) return;
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        this.onToast("当前浏览器或非 HTTPS 环境无法访问麦克风，请通过 HTTPS 打开", "error");
        return;
      }

      try {
        this.localStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
          video: false,
        });
      } catch (err) {
        const reason = err && err.name === "NotAllowedError"
          ? "麦克风权限被拒绝，请在浏览器地址栏允许麦克风权限"
          : "未检测到可用麦克风设备";
        this.onToast(reason, "error");
        return;
      }

      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        this.audioCtx = this.audioCtx || new AudioCtx();
        if (this.audioCtx.state === "suspended") {
          this.audioCtx.resume().catch(() => {});
        }
        const source = this.audioCtx.createMediaStreamSource(this.localStream);
        this.localAnalyser = this.audioCtx.createAnalyser();
        this.localAnalyser.fftSize = 256;
        source.connect(this.localAnalyser);
        this._startLevelMonitor();
      }

      this.joined = true;
      this.setMuted(startMuted);
      if (this.mode === "relay") {
        this._startRelayCapture();
      }

      if (this.socket) {
        this.socket.emit("voice_join", {
          room_code: this.roomCode,
          player_id: this.playerId,
          muted: this.muted,
          mode: this.mode,
        });
      }

      this._syncUI();
      this._syncPttUI();
      this.onToast(this.muted ? "🎙️ 已加入语音频道（当前闭麦）" : "🎙️ 已加入语音并开麦！", "success");
    }

    leave() {
      if (!this.joined) return;
      this.joined = false;
      this.muted = true;
      this.isSpeaking = false;
      this._stopRelayCapture();
      if (this.levelRaf) {
        cancelAnimationFrame(this.levelRaf);
        this.levelRaf = null;
      }
      if (this.localStream) {
        this.localStream.getTracks().forEach((t) => t.stop());
        this.localStream = null;
      }
      for (const peerId of Array.from(this.peers.keys())) {
        this._closePeer(peerId);
      }
      if (this.socket) {
        this.socket.emit("voice_leave", {
          room_code: this.roomCode,
          player_id: this.playerId,
        });
      }
      if (this.micFill) this.micFill.style.width = "0%";
      this._syncUI();
      this._syncPttUI();
      this._renderPeersUI();
      this.onSpeakingChange(this.playerId, false, true);
      this.onToast("已退出牌桌语音", "info");
    }

    setMuted(muted) {
      this.muted = !!muted;
      if (this.localStream) {
        this.localStream.getAudioTracks().forEach((t) => {
          t.enabled = !this.muted;
        });
      }
      if (this.muted) {
        this.isSpeaking = false;
      }
      if (this.joined && this.socket) {
        this.socket.emit("voice_state", {
          room_code: this.roomCode,
          player_id: this.playerId,
          muted: this.muted,
          speaking: !this.muted && this.isSpeaking,
          mode: this.mode,
        });
      }
      this.onSpeakingChange(this.playerId, !this.muted && this.isSpeaking, this.muted);
      this._syncUI();
    }

    toggleDeafen() {
      this.deafened = !this.deafened;
      for (const rec of this.peers.values()) {
        if (rec.audioEl) {
          rec.audioEl.muted = this.deafened || this.mutedPeers.has(rec.id);
        }
      }
      this._syncUI();
      this.onToast(this.deafened ? "🔇 已静音所有牌友语音" : "🔊 已恢复牌友语音播放", "info");
    }

    toggleMutePeer(peerId) {
      if (this.mutedPeers.has(peerId)) {
        this.mutedPeers.delete(peerId);
      } else {
        this.mutedPeers.add(peerId);
      }
      const rec = this.peers.get(peerId);
      if (rec && rec.audioEl) {
        rec.audioEl.muted = this.deafened || this.mutedPeers.has(peerId);
      }
      this._renderPeersUI();
      return this.mutedPeers.has(peerId);
    }

    isPeerMuted(peerId) {
      return this.mutedPeers.has(peerId);
    }

    setMode(nextMode) {
      if (this.mode === nextMode) return;
      this.mode = nextMode;
      this.modeSelect.value = nextMode;
      if (this.joined) {
        if (nextMode === "relay") {
          this._startRelayCapture();
          this.onToast("已切换至「兼容中继」语音模式（通过 HTTPS 443 稳定传输）", "info");
        } else {
          this._stopRelayCapture();
          for (const peerId of this.peers.keys()) {
            this._initiateOffer(peerId).catch(() => {});
          }
          this.onToast("已切换至「WebRTC 低延迟」语音模式", "info");
        }
        if (this.socket) {
          this.socket.emit("voice_state", {
            room_code: this.roomCode,
            player_id: this.playerId,
            muted: this.muted,
            speaking: this.isSpeaking,
            mode: this.mode,
          });
        }
      }
    }

    syncRoomVoicePeers(voicePeers) {
      if (!Array.isArray(voicePeers)) return;
      const aliveIds = new Set();
      for (const vp of voicePeers) {
        if (vp.id === this.playerId) continue;
        aliveIds.add(vp.id);
        const rec = this._ensurePeerRecord(vp.id, vp.name, vp.muted);
        rec.remoteMuted = !!vp.muted;
        rec.speaking = !!vp.speaking;
      }
      for (const peerId of Array.from(this.peers.keys())) {
        if (!aliveIds.has(peerId)) {
          this._closePeer(peerId);
        }
      }
      this._renderPeersUI();
    }

    _ensurePeerRecord(peerId, name, remoteMuted = false) {
      let rec = this.peers.get(peerId);
      if (!rec) {
        rec = {
          id: peerId,
          name: name || "牌友",
          pc: null,
          audioEl: null,
          remoteMuted: !!remoteMuted,
          speaking: false,
          state: "new",
        };
        this.peers.set(peerId, rec);
      } else if (name) {
        rec.name = name;
      }
      return rec;
    }

    _createPC(peerId) {
      const rec = this._ensurePeerRecord(peerId);
      if (rec.pc) {
        try { rec.pc.close(); } catch (_) {}
      }

      const pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
      rec.pc = pc;

      if (this.localStream) {
        this.localStream.getAudioTracks().forEach((track) => {
          pc.addTrack(track, this.localStream);
        });
      }

      pc.onicecandidate = (e) => {
        if (e.candidate && this.socket) {
          this.socket.emit("voice_signal", {
            room_code: this.roomCode,
            player_id: this.playerId,
            target_player_id: peerId,
            signal_type: "ice",
            payload: e.candidate,
          });
        }
      };

      pc.ontrack = (e) => {
        const stream = e.streams && e.streams[0];
        if (!stream) return;
        if (!rec.audioEl) {
          const audio = document.createElement("audio");
          audio.autoplay = true;
          audio.playsInline = true;
          audio.style.display = "none";
          document.body.appendChild(audio);
          rec.audioEl = audio;
        }
        rec.audioEl.srcObject = stream;
        rec.audioEl.muted = this.deafened || this.mutedPeers.has(peerId);
        rec.audioEl.play().catch(() => {});
      };

      pc.oniceconnectionstatechange = () => {
        rec.state = pc.iceConnectionState;
        if (pc.iceConnectionState === "failed" || pc.iceConnectionState === "disconnected") {
          // Auto-enable relay fallback seamlessly if P2P ICE cannot traverse symmetric NAT
          this.relayActivePeers.add(peerId);
          if (this.joined && !this.relayProcessor) {
            this._startRelayCapture();
          }
        } else if (pc.iceConnectionState === "connected" || pc.iceConnectionState === "completed") {
          this.relayActivePeers.delete(peerId);
          if (this.mode === "webrtc" && this.relayActivePeers.size === 0) {
            this._stopRelayCapture();
          }
        }
        this._renderPeersUI();
      };

      return pc;
    }

    async _initiateOffer(peerId) {
      if (!this.joined || !this.localStream) return;
      const pc = this._createPC(peerId);
      const offer = await pc.createOffer({ offerToReceiveAudio: true });
      await pc.setLocalDescription(offer);
      this.socket.emit("voice_signal", {
        room_code: this.roomCode,
        player_id: this.playerId,
        target_player_id: peerId,
        signal_type: "offer",
        payload: offer,
      });
    }

    async _handleOffer(peerId, offer) {
      const pc = this._createPC(peerId);
      await pc.setRemoteDescription(new RTCSessionDescription(offer));
      const answer = await pc.createAnswer();
      await pc.setLocalDescription(answer);
      this.socket.emit("voice_signal", {
        room_code: this.roomCode,
        player_id: this.playerId,
        target_player_id: peerId,
        signal_type: "answer",
        payload: answer,
      });
    }

    async _handleAnswer(peerId, answer) {
      const rec = this.peers.get(peerId);
      if (!rec || !rec.pc) return;
      await rec.pc.setRemoteDescription(new RTCSessionDescription(answer));
    }

    async _handleIce(peerId, candidate) {
      const rec = this.peers.get(peerId);
      if (!rec || !rec.pc) return;
      await rec.pc.addIceCandidate(new RTCIceCandidate(candidate));
    }

    _closePeer(peerId) {
      const rec = this.peers.get(peerId);
      if (!rec) return;
      if (rec.pc) {
        try { rec.pc.close(); } catch (_) {}
      }
      if (rec.audioEl) {
        rec.audioEl.srcObject = null;
        rec.audioEl.remove();
      }
      this.peers.delete(peerId);
      this.relayActivePeers.delete(peerId);
      this.relayPlayNextTime.delete(peerId);
    }

    _startLevelMonitor() {
      if (!this.localAnalyser) return;
      const data = new Uint8Array(this.localAnalyser.frequencyBinCount);
      const tick = () => {
        if (!this.joined || !this.localAnalyser) return;
        this.localAnalyser.getByteFrequencyData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i += 1) sum += data[i];
        const avg = sum / data.length;
        const pct = this.muted ? 0 : Math.min(100, Math.round((avg / 75) * 100));
        if (this.micFill) this.micFill.style.width = `${pct}%`;

        const speakingNow = !this.muted && avg > 12;
        const now = Date.now();
        if (speakingNow !== this.isSpeaking && now - this.lastSpeakingEmit > 160) {
          this.isSpeaking = speakingNow;
          this.lastSpeakingEmit = now;
          this.mainBtn.classList.toggle("speaking", speakingNow);
          this.onSpeakingChange(this.playerId, speakingNow, this.muted);
          if (this.socket) {
            this.socket.emit("voice_state", {
              room_code: this.roomCode,
              player_id: this.playerId,
              muted: this.muted,
              speaking: speakingNow,
              mode: this.mode,
            });
          }
        }
        this.levelRaf = requestAnimationFrame(tick);
      };
      this.levelRaf = requestAnimationFrame(tick);
    }

    // Fallback 16kHz PCM audio relay over Socket.IO
    _startRelayCapture() {
      if (!this.audioCtx || !this.localStream || this.relayProcessor) return;
      try {
        this.relaySource = this.audioCtx.createMediaStreamSource(this.localStream);
        const proc = this.audioCtx.createScriptProcessor(4096, 1, 1);
        const srcRate = this.audioCtx.sampleRate || 48000;
        const targetRate = 16000;
        const ratio = srcRate / targetRate;

        proc.onaudioprocess = (e) => {
          if (!this.joined || this.muted || !this.socket) return;
          if (this.mode !== "relay" && this.relayActivePeers.size === 0) return;
          const input = e.inputBuffer.getChannelData(0);
          let peak = 0;
          for (let i = 0; i < input.length; i += 1) {
            const a = Math.abs(input[i]);
            if (a > peak) peak = a;
          }
          if (peak < 0.015) return; // noise gate

          const outLen = Math.floor(input.length / ratio);
          const int16 = new Int16Array(outLen);
          for (let i = 0; i < outLen; i += 1) {
            const sample = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)]));
            int16[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
          }
          const bytes = new Uint8Array(int16.buffer);
          let bin = "";
          for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
          this.socket.emit("voice_relay_chunk", {
            room_code: this.roomCode,
            player_id: this.playerId,
            data: btoa(bin),
            sample_rate: targetRate,
          });
        };

        this.relaySource.connect(proc);
        proc.connect(this.audioCtx.destination);
        this.relayProcessor = proc;
      } catch (err) {
        console.warn("relay capture error", err);
      }
    }

    _stopRelayCapture() {
      if (this.relayProcessor) {
        try { this.relayProcessor.disconnect(); } catch (_) {}
        this.relayProcessor = null;
      }
      if (this.relaySource) {
        try { this.relaySource.disconnect(); } catch (_) {}
        this.relaySource = null;
      }
    }

    _playRelayChunk(fromId, b64, sampleRate) {
      if (!this.audioCtx) {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        this.audioCtx = new AudioCtx();
      }
      if (this.audioCtx.state === "suspended") {
        this.audioCtx.resume().catch(() => {});
      }
      try {
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
        const int16 = new Int16Array(bytes.buffer);
        const float32 = new Float32Array(int16.length);
        for (let i = 0; i < int16.length; i += 1) float32[i] = int16[i] / 0x8000;

        const buffer = this.audioCtx.createBuffer(1, float32.length, sampleRate);
        buffer.copyToChannel(float32, 0);
        const src = this.audioCtx.createBufferSource();
        src.buffer = buffer;
        src.connect(this.audioCtx.destination);

        const now = this.audioCtx.currentTime;
        let nextTime = this.relayPlayNextTime.get(fromId) || now;
        if (nextTime < now || nextTime - now > 0.5) nextTime = now + 0.02;
        src.start(nextTime);
        this.relayPlayNextTime.set(fromId, nextTime + buffer.duration);
      } catch (_) {
        // ignore malformed chunk
      }
    }

    _syncUI() {
      this.mainBtn.classList.remove("joined-muted", "joined-live", "speaking");
      if (!this.joined) {
        this.mainIco.textContent = "🎙️";
        this.mainText.textContent = "加入语音";
        this.meterBars.classList.add("hidden");
        this.deafenBtn.classList.add("hidden");
        this.leaveBtn.classList.add("hidden");
        this.statusTag.textContent = "未加入";
        this.statusTag.classList.remove("connected");
      } else {
        this.deafenBtn.classList.remove("hidden");
        this.leaveBtn.classList.remove("hidden");
        this.statusTag.textContent = this.mode === "relay" ? "已连接 · 中继" : "已连接";
        this.statusTag.classList.add("connected");
        this.deafenBtn.textContent = this.deafened ? "🔇" : "🔊";
        if (this.muted) {
          this.mainBtn.classList.add("joined-muted");
          this.mainIco.textContent = "🔇";
          this.mainText.textContent = this.pttMode ? "按住说话" : "已闭麦";
          this.meterBars.classList.add("hidden");
        } else {
          this.mainBtn.classList.add("joined-live");
          if (this.isSpeaking) this.mainBtn.classList.add("speaking");
          this.mainIco.textContent = "🎙️";
          this.mainText.textContent = "开麦中";
          this.meterBars.classList.remove("hidden");
        }
      }
    }

    _syncPttUI() {
      this.pttHoldBtn.classList.toggle("hidden", !(this.joined && this.pttMode));
    }

    _renderPeersUI() {
      if (!this.peersListEl) return;
      const items = [];
      if (this.joined) {
        items.push(`
          <div class="voice-peer-row">
            <span>🎙️ 你（${this.muted ? "已闭麦" : "开麦中"}）</span>
            <span class="voice-tag connected">${this.mode === "relay" ? "中继" : "实时"}</span>
          </div>
        `);
      }
      for (const rec of this.peers.values()) {
        const mutedByMe = this.mutedPeers.has(rec.id);
        const stateLabel = rec.remoteMuted ? "闭麦" : (rec.speaking ? "说话中..." : "在线");
        items.push(`
          <div class="voice-peer-row">
            <span>${rec.speaking ? "🟢" : "🎙️"} ${rec.name} <small style="color:var(--muted)">(${stateLabel})</small></span>
            <button type="button" class="btn-ghost btn-sm peer-mute-toggle" data-peer-id="${rec.id}">
              ${mutedByMe ? "取消屏蔽" : "屏蔽TA"}
            </button>
          </div>
        `);
      }
      this.peersListEl.innerHTML = items.length ? items.join("") : `<div class="voice-empty">暂无成员加入语音频道</div>`;
      this.peersListEl.querySelectorAll(".peer-mute-toggle").forEach((btn) => {
        btn.addEventListener("click", () => this.toggleMutePeer(btn.dataset.peerId));
      });
      this.onPeersChange(this.peers.size + (this.joined ? 1 : 0));
    }
  }

  window.PokerVoiceEngine = PokerVoiceEngine;
})();
