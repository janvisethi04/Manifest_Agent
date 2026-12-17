(() => {
  const audio = document.getElementById("manifestAmbience");
  const controls = [...document.querySelectorAll("[data-ambience-toggle]")];
  const microphoneRequests = new Set();
  const activeStreams = new Map();
  let enabled = false;
  let revision = 0;

  function update() {
    const current = ++revision;
    const microphoneActive = microphoneRequests.size > 0 || activeStreams.size > 0;
    const state = !enabled ? "off" : microphoneActive ? "paused" : "on";
    for (const control of controls) {
      control.setAttribute("aria-pressed", String(enabled));
      control.dataset.state = state;
      control.querySelector("[data-ambience-label]").textContent =
        { off: "Sound off", paused: "Sound paused", on: "Sound on" }[state];
    }
    if (state !== "on") {
      audio.pause();
      return;
    }
    audio.play().catch(() => {
      if (revision !== current) return;
      enabled = false;
      update();
    });
  }

  for (const control of controls) {
    control.addEventListener("click", () => {
      enabled = !enabled;
      update();
    });
  }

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
