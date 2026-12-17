(() => {
  const audio = document.getElementById("manifestAmbience");
  const controls = [...document.querySelectorAll("[data-ambience-toggle]")];
  const microphoneRequests = new Set();
  const activeStreams = new Map();
  const preferenceKey = "manifest-background-sound";
  let enabled = true;
  try { enabled = localStorage.getItem(preferenceKey) !== "off"; } catch {}
  let state = "ready";
  let playPending = false;
  let revision = 0;

  function render(nextState) {
    state = nextState;
    for (const control of controls) {
      control.setAttribute("aria-pressed", String(state === "on" || state === "paused"));
      control.dataset.state = state;
      control.querySelector("[data-ambience-label]").textContent =
        { off: "Sound off", paused: "Sound paused", on: "Sound on", ready: "Play sound" }[state];
    }
  }

  function update() {
    const microphoneActive = microphoneRequests.size > 0 || activeStreams.size > 0;
    if (!enabled || microphoneActive) {
      revision++;
      playPending = false;
      audio.pause();
      render(enabled ? "paused" : "off");
      return;
    }
    if (playPending) return;
    const current = ++revision;
    playPending = true;
    render("ready");
    audio.play().then(
      () => { if (revision === current) render("on"); },
      () => { if (revision === current) render("ready"); },
    ).finally(() => { if (revision === current) playPending = false; });
  }

  for (const control of controls) {
    control.addEventListener("click", () => {
      enabled = state === "ready" || !enabled;
      try { localStorage.setItem(preferenceKey, enabled ? "on" : "off"); } catch {}
      update();
    });
  }
  function startOnInteraction(event) {
    if (enabled && state === "ready" && !event.target.closest?.("[data-ambience-toggle]")) update();
  }
  document.addEventListener("click", startOnInteraction);
  document.addEventListener("keydown", startOnInteraction);
  update();

  function release(stream) {
    const forget = activeStreams.get(stream);
    if (!forget) return;
    forget();
    activeStreams.delete(stream);
    update();
  }

  window.manifestAmbience = {
    async capture(openMicrophone) {
      const request = {};
      const wasPlaying = !audio.paused;
      microphoneRequests.add(request);
      update();
      try {
        // Give the speakers a moment to drain before opening the microphone.
        if (wasPlaying) await new Promise(resolve => setTimeout(resolve, 120));
        const stream = await openMicrophone();
        const tracks = stream.getAudioTracks().filter(track => track.readyState === "live");
        if (tracks.length && !activeStreams.has(stream)) {
          const onEnded = () => {
            if (tracks.every(track => track.readyState === "ended")) release(stream);
          };
          for (const track of tracks) track.addEventListener("ended", onEnded);
          activeStreams.set(stream, () => {
            for (const track of tracks) track.removeEventListener("ended", onEnded);
          });
        }
        return stream;
      } finally {
        microphoneRequests.delete(request);
        update();
      }
    },
    release,
  };
})();
