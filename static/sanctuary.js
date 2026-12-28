
    const chatLog = document.getElementById("chatLog");
    const chatForm = document.getElementById("chatForm");
    const chatInput = document.getElementById("chatInput");
    let chatHistory = [];

    function addMessage(role, text) {
      const div = document.createElement("div");
      div.className = "msg " + (role === "user" ? "user" : "hero");
      div.textContent = text;
      chatLog.appendChild(div);
      chatLog.scrollTop = chatLog.scrollHeight;
      return div;
    }

    const orbWrap = document.getElementById("orbWrap");
    function setOrbState(state) {
      orbWrap.classList.remove("listening", "speaking");
      if (state) orbWrap.classList.add(state);
    }

    const boardModal = document.getElementById("boardModal");
    const boardImage = document.getElementById("boardImage");
    const boardImageWrap = document.getElementById("boardImageWrap");
    const boardLink = document.getElementById("boardLink");
    const boardSkeleton = document.getElementById("boardSkeleton");
    const boardStatus = document.getElementById("boardStatus");
    const pastSessions = document.getElementById("pastSessions");
    const practiceList = document.getElementById("practiceList");
    const recoList = document.getElementById("recoList");
    const practiceEmpty = "Your daily practice is still being prepared.";
    const recoEmpty = "Your recommendations are still being prepared.";

    const today = new Date();
    document.getElementById("todayDate").textContent = new Intl.DateTimeFormat("en", {
      weekday: "long", month: "long", day: "numeric",
    }).format(today);

    // History integration so the hardware/browser Back button (desktop or mobile) closes the
    // modal and stays on the dashboard instead of navigating away. Every path that closes the
    // dialog funnels through dialog.close(), which always fires the native "close" event (Escape
    // key included) — so that single listener is the one place that pops the pushed history
    // entry, except when the close itself was *caused* by Back (popstate), where the entry is
    // already gone and popping again would skip an extra page.
    let boardModalClosingFromPopState = false;
    function openBoardModal() {
      if (boardImageWrap.hidden) return;
      document.getElementById("boardModalImage").src = boardImage.src;
      document.getElementById("boardDownload").href = boardImage.src;
      document.body.style.overflow = "hidden";
    boardModal.showModal();
      history.pushState({ modal: "board" }, "");
    }
    function closeBoardModal() {
      if (boardModal.open) boardModal.close();
    }
    boardLink.addEventListener("click", openBoardModal);
    document.getElementById("boardPreview").addEventListener("click", openBoardModal);
    document.getElementById("boardModalClose").addEventListener("click", closeBoardModal);
    boardModal.addEventListener("click", (event) => {
      if (event.target === boardModal) closeBoardModal();
    });
    boardModal.addEventListener("close", () => { document.body.style.overflow = ""; });
    boardModal.addEventListener("close", () => {
      if (!boardModalClosingFromPopState && history.state && history.state.modal === "board") {
        history.back();
      }
    });
    window.addEventListener("popstate", () => {
      if (boardModal.open) {
        boardModalClosingFromPopState = true;
        boardModal.close();
        boardModalClosingFromPopState = false;
      }
    });

    const boardMetaById = new Map();
    let latestBoardMeta = null;
    function formatBoardTime(epochSec, short) {
      if (!epochSec) return "";
      const dt = new Date(Number(epochSec) * 1000);
      if (Number.isNaN(dt.getTime())) return "";
      return new Intl.DateTimeFormat(undefined, short
        ? { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }
        : { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }
      ).format(dt);
    }

    function showPreparing() {
      boardImageWrap.hidden = true;
      boardLink.hidden = true;
      boardSkeleton.hidden = true;
      boardStatus.textContent = "Your board is still being prepared. Check back soon.";
    }

    function renderBoard(callId) {
      boardImageWrap.hidden = true;
      boardLink.hidden = true;
      boardSkeleton.hidden = false;
      boardStatus.textContent = "Loading your board…";
      boardImage.onload = () => {
        boardSkeleton.hidden = true;
        boardImageWrap.hidden = false;
        boardLink.hidden = false;
        const meta = callId ? boardMetaById.get(callId) : latestBoardMeta;
        const ts = meta ? formatBoardTime(meta.created_at, false) : "";
        boardStatus.textContent = ts
          ? "Your words become your reality · Created " + ts
          : "Your words become your reality";
      };
      boardImage.onerror = () => {
        boardSkeleton.hidden = true;
        boardStatus.textContent = "Your board is still being prepared. Check back soon.";
      };
      const params = new URLSearchParams({ ts: Date.now() });
      if (callId) params.set("call_id", callId);
      boardImage.src = "/api/dashboard/board-image?" + params;
    }
    pastSessions.addEventListener("change", async () => {
      const cid = pastSessions.value;
      renderBoard(cid);
      try {
        const res = await fetch("/api/dashboard/me?call_id=" + encodeURIComponent(cid), { cache: "no-store" });
        if (res.ok) {
          const d = await res.json();
          const bd = d.board_data || d.board || {};
          if (bd.affirmation) {
            document.getElementById("affirmationText").textContent = bd.affirmation;
            document.getElementById("affirmationCard").hidden = false;
          }
          renderPractice(d.daily_practice || []);
          renderRecommendations(bd.recommendations || []);
        }
      } catch (_) {}
    });

    function emptyList(list, text) {
      const message = document.createElement("p");
      message.className = "empty-note";
      message.textContent = text;
      list.replaceChildren(message);
    }

    function addRemoveButton(row, url, title, removed) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "row-remove";
      button.textContent = "×";
      button.setAttribute("aria-label", "Remove " + title);
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const response = await fetch(url, { method: "DELETE" });
          if (!response.ok) throw new Error();
          row.remove();
          removed();
        } catch {
          button.disabled = false;
          button.textContent = "Retry";
        }
      });
      row.append(button);
    }

    function renderRecommendations(items) {
      recoList.replaceChildren();
      if (!items.length) emptyList(recoList, recoEmpty);
      for (const item of items) {
        const row = document.createElement("div");
        row.className = "reco-item";
        const title = document.createElement("span");
        title.className = "reco-title";
        title.textContent = item.title || "Resource";
        const detail = document.createElement("span");
        detail.className = "reco-sub";
        detail.textContent = item.why_it_fits || "";
        const body = document.createElement("span");
        body.className = "reco-body";
        body.append(title, detail);
        row.append(body);
        if (/^https?:\/\//i.test(item.url || "")) {
          const link = document.createElement("a");
          link.className = "reco-arrow";
          link.href = item.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = "→";
          link.setAttribute("aria-label", "Open " + title.textContent);
          row.append(link);
        }
        addRemoveButton(row, "/api/dashboard/recommendations/" + encodeURIComponent(item.reco_key),
          title.textContent, () => { if (!recoList.children.length) emptyList(recoList, recoEmpty); });
        recoList.append(row);
      }
    }

    function recalcPracticeProgress() {
      const total = practiceList.querySelectorAll(".practice-check").length;
      const done = practiceList.querySelectorAll(".practice-check:checked").length;
      document.getElementById("practiceCount").textContent = total ? `${done} of ${total} complete` : "";
      document.getElementById("practiceProgress").style.width = total ? `${done / total * 100}%` : "0%";
    }

    function createPracticeRow(item) {
      const row = document.createElement("div");
      row.className = "practice-item";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.className = "practice-check";
      checkbox.checked = item.checked;
      const label = document.createElement("label");
      label.append(checkbox, item.title);
      row.append(label);
      if (item.duration || item.kind === "custom") {
        const duration = document.createElement("span");
        duration.className = "practice-time";
        duration.textContent = item.duration || item.detail || "";
        row.append(duration);
      }
      checkbox.addEventListener("change", async () => {
        const checked = checkbox.checked;
        checkbox.disabled = true;
        try {
          const response = await fetch("/api/dashboard/practice/toggle", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id: item.id, checked }),
          });
          if (!response.ok) throw new Error();
        } catch {
          checkbox.checked = !checked;
          document.getElementById("practiceCount").textContent = "Could not save. Try again.";
          return;
        } finally {
          checkbox.disabled = false;
        }
        recalcPracticeProgress();
      });
      addRemoveButton(row, "/api/dashboard/practice/" + encodeURIComponent(item.id), item.title, () => {
        if (!practiceList.children.length) emptyList(practiceList, practiceEmpty);
        recalcPracticeProgress();
      });
      return row;
    }

    function renderPractice(items) {
      practiceList.replaceChildren();
      if (!items.length) emptyList(practiceList, practiceEmpty);
      for (const item of items) practiceList.append(createPracticeRow(item));
      recalcPracticeProgress();
    }

    function addPracticeRow(item) {
      if (!practiceList.querySelector(".practice-check")) practiceList.replaceChildren();
      practiceList.append(createPracticeRow(item));
      recalcPracticeProgress();
    }

    async function loadDashboard() {
      try {
        const response = await fetch("/api/dashboard/me", { cache: "no-store" });
        if (!response.ok) throw new Error();
        const data = await response.json();
        const boardStatus = data.board_status || "ready";
        if (boardStatus !== "ready" && boardStatus !== "preparing") {
          document.getElementById("noBoardCard").hidden = false;
          return;
        }
        const boardData = data.board_data || {};
        const name = (data.user_name || "").trim();
        if (name) {
          const greetingName = document.getElementById("greetingName");
          greetingName.querySelector("em").textContent = name + ".";
          greetingName.hidden = false;
          document.getElementById("avatarInitial").textContent = name[0].toUpperCase();
        }
        if (boardData.affirmation) {
          document.getElementById("affirmationText").textContent = boardData.affirmation;
          document.getElementById("affirmationCard").hidden = false;
        }
        const boards = data.boards || [];
        boardMetaById.clear();
        boards.forEach((b) => boardMetaById.set(b.call_id, b));
        latestBoardMeta = boards[0] || null;
        if (boards.length >= 1) {
          pastSessions.replaceChildren(...boards.map((board, index) => {
            const ver = boards.length - index;
            const ts = formatBoardTime(board.created_at, true);
            const label = `Version ${ver}${index === 0 ? " (Latest)" : ""}`;
            return new Option(label, board.call_id);
          }));
          pastSessions.hidden = false;
        }
        if (boardStatus === "preparing") {
          showPreparing();
        } else {
          renderBoard();
        }
        renderPractice(data.daily_practice || []);
        renderRecommendations(boardData.recommendations || []);
        addMessage("hero", name ? `Hi ${name}. What would you like to reflect on today?` : "Hi. What would you like to reflect on today?");
        document.getElementById("content").hidden = false;
      } catch {
        document.getElementById("loadError").hidden = false;
      }
    }

    chatForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const message = chatInput.value.trim();
      if (!message) return;
      addMessage("user", message);
      chatInput.value = "";
      chatInput.disabled = true;
      try {
        const response = await fetch("/api/dashboard/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message, history: chatHistory.slice(-20) }),
        });
        if (!response.ok) {
          addMessage("hero", "Sorry, I couldn't respond just now. Please try again.");
        } else {
          const data = await response.json();
          addMessage("hero", data.reply);
          chatHistory.push({ role: "user", text: message }, { role: "hero", text: data.reply });
        }
      } catch {
        addMessage("hero", "Sorry, I couldn't respond just now. Please try again.");
      } finally {
        chatInput.disabled = false;
        chatInput.focus();
      }
    });

    document.getElementById("logoutBtn").addEventListener("click", async () => {
      if (voiceActive) stopVoice();
      try { await fetch("/api/dashboard/logout", { method: "POST" }); } catch {}
      window.location.href = "/";
    });

    // --- Voice debrief: minimal client for /ws/dashboard-voice. Same wire protocol as the
    // onboarding call (16kHz PCM mic frames out, 24kHz PCM frames in, JSON control messages) but
    // without that page's call-timing/reconnect/barge-in-metrics machinery — a short on-demand
    // debrief doesn't need it.
    const voiceToggleBtn = document.getElementById("voiceToggleBtn");
    const voiceStatus = document.getElementById("voiceStatus");
    const voicePanel = document.getElementById("voicePanel");
    let voiceWs = null;
    let voiceActive = false;
    let voiceStarting = false;
    let captureCtx = null, captureNode = null, micStream = null;
    let playCtx = null, playerNode = null;
    // activeBubble tracks the chat bubble currently being filled, keyed by role — chunks for a
    // role are appended live as they arrive instead of being buffered until turn_complete, which
    // is what the proven /ws/voice page (static/index.html) already does. The previous version
    // only created the user's bubble at turn_complete using a buffered string; since the hero's
    // bubble for the same turn had already been created earlier (as its own chunks streamed in),
    // the user's own words either rendered out of order or never rendered at all whenever
    // turn_complete didn't fire cleanly (e.g. on barge-in).
    let activeBubble = { role: null, el: null, text: "" };

    function setVoiceStatus(text, live) {
      voiceStatus.textContent = text;
      voiceStatus.classList.toggle("is-live", Boolean(live));
    }

    async function initPlayback() {
      playCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      const code = `
        class PcmPlayer extends AudioWorkletProcessor {
          constructor() {
            super();
            this._ring = new Float32Array(24000 * 20);
            this._r = 0; this._w = 0; this._count = 0;
            this.port.onmessage = (e) => {
              if (e.data.type === "clear") { this._r = 0; this._w = 0; this._count = 0; return; }
              const arr = e.data.samples;
              for (let i = 0; i < arr.length; i++) {
                if (this._count < this._ring.length) {
                  this._ring[this._w] = arr[i];
                  this._w = (this._w + 1) % this._ring.length;
                  this._count++;
                }
              }
            };
          }
          process(inputs, outputs) {
            const out = outputs[0][0];
            for (let i = 0; i < out.length; i++) {
              if (this._count > 0) {
                out[i] = this._ring[this._r];
                this._r = (this._r + 1) % this._ring.length;
                this._count--;
              } else {
                out[i] = 0;
              }
            }
            return true;
          }
        }
        registerProcessor("pcm-player", PcmPlayer);
      `;
      const blobUrl = URL.createObjectURL(new Blob([code], { type: "application/javascript" }));
      await playCtx.audioWorklet.addModule(blobUrl);
      URL.revokeObjectURL(blobUrl);
      playerNode = new AudioWorkletNode(playCtx, "pcm-player");
      playerNode.connect(playCtx.destination);
    }

    function playPcm24k(buffer) {
      if (!playerNode) return;
      const evenLen = buffer.byteLength - (buffer.byteLength % 2);
      if (evenLen <= 0) return;
      const pcm16 = new Int16Array(buffer, 0, evenLen / 2);
      const float32 = new Float32Array(pcm16.length);
      for (let i = 0; i < pcm16.length; i++) float32[i] = pcm16[i] / 32768.0;
      playerNode.port.postMessage({ samples: float32 }, [float32.buffer]);
    }

    function clearPlayback() {
      if (playerNode) playerNode.port.postMessage({ type: "clear" });
    }

    async function startMic() {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      captureCtx = new (window.AudioContext || window.webkitAudioContext)();
      const source = captureCtx.createMediaStreamSource(micStream);
      const code = `
        class PcmProcessor extends AudioWorkletProcessor {
          constructor() {
            super();
            this._buf = new Int16Array(1024); this._idx = 0;
            this._ratio = sampleRate / 16000; this._acc = 0; this._accCount = 0; this._phase = 0;
          }
          _push(s) {
            const c = Math.max(-1, Math.min(1, s));
            this._buf[this._idx++] = c < 0 ? c * 0x8000 : c * 0x7FFF;
            if (this._idx >= this._buf.length) {
              this.port.postMessage({ buffer: this._buf.buffer }, [this._buf.buffer]);
              this._buf = new Int16Array(1024); this._idx = 0;
            }
          }
          process(inputs) {
            const input = inputs[0];
            if (input && input[0]) {
              const f32 = input[0];
              for (let i = 0; i < f32.length; i++) {
                this._acc += f32[i]; this._accCount++; this._phase += 1;
                if (this._phase >= this._ratio) {
                  this._push(this._acc / this._accCount);
                  this._acc = 0; this._accCount = 0; this._phase -= this._ratio;
                }
              }
            }
            return true;
          }
        }
        registerProcessor("pcm-processor", PcmProcessor);
      `;
      const blobUrl = URL.createObjectURL(new Blob([code], { type: "application/javascript" }));
      await captureCtx.audioWorklet.addModule(blobUrl);
      URL.revokeObjectURL(blobUrl);
      captureNode = new AudioWorkletNode(captureCtx, "pcm-processor");
      captureNode.port.onmessage = (e) => {
        if (voiceWs && voiceWs.readyState === WebSocket.OPEN) voiceWs.send(e.data.buffer);
      };
      const sink = captureCtx.createGain();
      sink.gain.value = 0;
      source.connect(captureNode);
      captureNode.connect(sink);
      sink.connect(captureCtx.destination);
    }

    function stopVoice() {
      voiceActive = false;
      voiceToggleBtn.textContent = "Start voice conversation";
      voiceToggleBtn.classList.remove("is-live");
      setVoiceStatus("");
      setOrbState(null);
      activeBubble = { role: null, el: null, text: "" };
      if (voiceWs && voiceWs.readyState === WebSocket.OPEN) {
        try { voiceWs.send(JSON.stringify({ type: "end" })); } catch {}
      }
      if (voiceWs) { voiceWs.close(); voiceWs = null; }
      if (captureNode) { captureNode.disconnect(); captureNode = null; }
      if (micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; }
      if (captureCtx) { captureCtx.close().catch(() => {}); captureCtx = null; }
      if (playCtx) { playCtx.close().catch(() => {}); playCtx = null; playerNode = null; }
    }

    async function startVoice() {
      try {
        await initPlayback();
        await startMic();
      } catch (err) {
        stopVoice();
        setVoiceStatus("Microphone access is needed for voice. You can still ask in writing.", false);
        return;
      }
      openCoachPanel();
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      voiceWs = new WebSocket(`${proto}//${location.host}/ws/dashboard-voice`);
      voiceWs.binaryType = "arraybuffer";
      voiceActive = true;
      voiceToggleBtn.textContent = "End voice conversation";
      voiceToggleBtn.classList.add("is-live");
      setVoiceStatus("Connecting…", false);

      voiceWs.onopen = () => {
        voiceWs.send(JSON.stringify({ type: "config", voice: "Aoede" }));
      };
      voiceWs.onmessage = (event) => {
        if (typeof event.data !== "string") {
          playPcm24k(event.data);
          return;
        }
        let msg;
        try { msg = JSON.parse(event.data); } catch { return; }
        if (msg.type === "ready") {
          setVoiceStatus("Hero is listening…", true);
          setOrbState("listening");
        } else if (msg.type === "interrupted") {
          clearPlayback();
          activeBubble = { role: null, el: null, text: "" };
          setOrbState("listening");
        } else if (msg.type === "transcript") {
          if (activeBubble.role !== msg.role) {
            activeBubble = { role: msg.role, el: addMessage(msg.role, ""), text: "" };
          }
          activeBubble.text += msg.text;
          activeBubble.el.textContent = activeBubble.text;
          chatLog.scrollTop = chatLog.scrollHeight;
          setOrbState(msg.role === "hero" ? "speaking" : "listening");
        } else if (msg.type === "turn_complete") {
          activeBubble = { role: null, el: null, text: "" };
          setOrbState("listening");
        } else if (msg.type === "error") {
          setVoiceStatus(msg.message || "Voice error.", false);
        }
      };
      voiceWs.onclose = () => {
        if (voiceActive) stopVoice();
      };
      voiceWs.onerror = () => {
        setVoiceStatus("Voice connection lost.", false);
      };
    }

    voiceToggleBtn.addEventListener("click", () => {
      if (voiceStarting) return;
      if (voiceActive) {
        stopVoice();
        return;
      }
      voiceStarting = true;
      voiceToggleBtn.disabled = true;
      startVoice().catch(() => {
        stopVoice();
        setVoiceStatus("Voice could not connect. Try again or ask in writing.", false);
      }).finally(() => {
        voiceStarting = false;
        voiceToggleBtn.disabled = false;
      });
    });


    const askCoachBtn = document.getElementById("askCoachBtn");
    function openCoachPanel() {
      voicePanel.hidden = false;
      askCoachBtn.setAttribute("aria-expanded", "true");
    }
    askCoachBtn.addEventListener("click", () => {
      openCoachPanel();
      chatInput.focus();
    });
    loadDashboard();
  document.addEventListener('submit', async (e) => {
    if (!e.target || e.target.id !== 'addPracticeForm') return;
    e.preventDefault();
    const inp = document.getElementById('newPracticeInput');
    const title = (inp && inp.value || '').trim();
    if (!title) return;
    const res = await fetch('/api/dashboard/practice', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({title, duration: '5 min'})
    });
    if (res.ok) {
      const item = await res.json();
      inp.value = '';
      addPracticeRow({ ...item, kind: 'custom' });
    }
  });

  document.addEventListener('submit', async (e) => {
    if (!e.target || e.target.id !== 'addRecoForm') return;
    e.preventDefault();
    const titleInp = document.getElementById('newRecoTitle');
    const urlInp = document.getElementById('newRecoUrl');
    const whyInp = document.getElementById('newRecoWhy');
    const title = (titleInp && titleInp.value || '').trim();
    const url = (urlInp && urlInp.value || '').trim();
    const why_it_fits = (whyInp && whyInp.value || '').trim();
    if (!title || !url) return;
    const res = await fetch('/api/dashboard/recommendations', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({title, url, why_it_fits})
    });
    if (res.ok) { titleInp.value = ''; urlInp.value = ''; whyInp.value = ''; location.reload(); }
  });


;(function () {
  const inviteBtn = document.getElementById("inviteBtn");
  if (!inviteBtn) return;
  inviteBtn.addEventListener("click", async () => {
    const shareUrl = "https://manifest2027.theconverseai.com/";
    if (navigator.share) {
      try {
        await navigator.share({ title: "Manifest 2027 — Trust your voice", text: "Design your 2027 with Hero:", url: shareUrl });
        return;
      } catch (_) {}
    }
    try {
      await navigator.clipboard.writeText(shareUrl);
      const orig = inviteBtn.textContent;
      inviteBtn.textContent = "Link copied! ✓";
      setTimeout(() => { inviteBtn.textContent = orig; }, 2000);
    } catch (_) {
      window.prompt("Share this link with your friends:", shareUrl);
    }
  });
})();
