(() => {
  document.addEventListener("play", (event) => {
    if (!(event.target instanceof HTMLAudioElement)) return;
    document.querySelectorAll("audio").forEach((player) => {
      if (player !== event.target) player.pause();
    });
  }, true);

  document.addEventListener("ended", (event) => {
    if (!(event.target instanceof HTMLAudioElement)) return;
    const players = Array.from(document.querySelectorAll("audio"));
    const currentIndex = players.indexOf(event.target);
    if (currentIndex < 0) return;
    const next = players[currentIndex + 1];
    if (!next) return;
    const playback = next.play();
    playback?.catch(() => {});
  }, true);

  const connectedYouTubePlayers = new WeakSet();
  let youtubeApiPromise = null;

  function youtubeFrames(root) {
    const frames = [];
    if (root instanceof Element && root.matches(".youtube-embed iframe")) frames.push(root);
    root.querySelectorAll?.(".youtube-embed iframe").forEach((frame) => frames.push(frame));
    return frames;
  }

  function connectYouTubePlayers(root = document) {
    if (!window.YT?.Player) return;
    youtubeFrames(root).forEach((frame) => {
      if (!frame.isConnected || connectedYouTubePlayers.has(frame)) return;
      connectedYouTubePlayers.add(frame);
      new window.YT.Player(frame, {
        events: {
          onStateChange(event) {
            if (event.data === window.YT.PlayerState.PLAYING) {
              document.querySelectorAll("audio").forEach((player) => player.pause());
            }
          },
        },
      });
    });
  }

  function ensureYouTubeApi(root) {
    if (!youtubeFrames(root).length) return;
    if (window.YT?.Player) {
      connectYouTubePlayers(root);
      return;
    }
    if (!youtubeApiPromise) {
      youtubeApiPromise = new Promise((resolve) => {
        const previousReady = window.onYouTubeIframeAPIReady;
        window.onYouTubeIframeAPIReady = () => {
          try {
            previousReady?.();
          } finally {
            resolve();
          }
        };
        const script = document.createElement("script");
        script.src = "https://www.youtube.com/iframe_api";
        script.async = true;
        script.onerror = () => resolve();
        document.head.append(script);
      });
    }
    youtubeApiPromise.then(() => connectYouTubePlayers(root));
  }

  ensureYouTubeApi(document);
  new MutationObserver((records) => {
    records.forEach((record) => record.addedNodes.forEach((node) => {
      if (node instanceof Element) ensureYouTubeApi(node);
    }));
  }).observe(document.documentElement, { childList: true, subtree: true });

  const postList = document.querySelector("#post-list");
  const loadOlderLink = document.querySelector("#load-older");
  const loadStatus = document.querySelector("#load-status");

  if (postList && loadOlderLink) {
    loadOlderLink.addEventListener("click", async (event) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
        return;
      }
      event.preventDefault();
      if (loadOlderLink.getAttribute("aria-busy") === "true") return;

      loadOlderLink.setAttribute("aria-busy", "true");
      if (loadStatus) loadStatus.textContent = "Loading older posts…";
      try {
        const response = await fetch(loadOlderLink.href);
        if (!response.ok) throw new Error(`Request failed (${response.status})`);
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const olderPosts = page.querySelectorAll("#post-list > .post");
        if (!olderPosts.length) throw new Error("The archive page contains no posts.");
        postList.append(...Array.from(olderPosts));

        const nextLink = page.querySelector("#load-older");
        if (nextLink) {
          loadOlderLink.href = nextLink.href;
        } else {
          loadOlderLink.remove();
        }
        if (loadStatus) {
          loadStatus.textContent = `Loaded ${olderPosts.length} older post${olderPosts.length === 1 ? "" : "s"}.`;
        }
      } catch {
        if (loadStatus) loadStatus.textContent = "Could not load posts. Use the link to open the archive page.";
        window.location.assign(loadOlderLink.href);
      } finally {
        loadOlderLink.removeAttribute("aria-busy");
      }
    });
  }

  const dialog = document.querySelector("#lightbox");
  if (!dialog || typeof dialog.showModal !== "function") return;

  const image = dialog.querySelector(".lightbox-image");
  const viewport = dialog.querySelector(".lightbox-viewport");
  const counter = dialog.querySelector(".lightbox-counter");
  const closeButton = dialog.querySelector(".lightbox-close");
  const zoomButton = dialog.querySelector(".lightbox-zoom");
  const previousButton = dialog.querySelector(".lightbox-prev");
  const nextButton = dialog.querySelector(".lightbox-next");
  let gallery = [];
  let currentIndex = 0;
  let activatedImage = null;
  let zoomed = false;
  let offsetX = 0;
  let offsetY = 0;
  let activePointer = null;
  let positioned = false;

  function positionImage() {
    if (!zoomed || !image.naturalWidth) return;
    const width = Math.max(image.naturalWidth, viewport.clientWidth);
    const height = Math.max(image.naturalHeight, viewport.clientHeight);
    const scale = Math.max(width / image.naturalWidth, height / image.naturalHeight);
    const renderedWidth = image.naturalWidth * scale;
    const renderedHeight = image.naturalHeight * scale;
    if (!positioned) {
      offsetX = (viewport.clientWidth - renderedWidth) / 2;
      offsetY = (viewport.clientHeight - renderedHeight) / 2;
      positioned = true;
    }
    offsetX = Math.max((viewport.clientWidth - renderedWidth) / 2, Math.min(0, offsetX));
    offsetY = Math.max((viewport.clientHeight - renderedHeight) / 2, Math.min(0, offsetY));
    image.style.width = `${renderedWidth}px`;
    image.style.height = `${renderedHeight}px`;
    image.style.transform = `translate(${offsetX}px, ${offsetY}px)`;
  }

  function setZoom(enabled) {
    zoomed = enabled;
    activePointer = null;
    viewport.classList.remove("is-dragging");
    dialog.classList.toggle("is-zoomed", enabled);
    zoomButton.setAttribute("aria-pressed", String(enabled));
    zoomButton.setAttribute("aria-label", enabled ? "Fit image to window" : "View full-resolution image");
    zoomButton.title = enabled ? "Fit image to window" : "View full-resolution image";
    image.style.width = "";
    image.style.height = "";
    image.style.transform = "";
    offsetX = 0;
    offsetY = 0;
    positioned = false;
    if (enabled) positionImage();
  }

  function showImage(index) {
    if (!gallery.length) return;
    currentIndex = (index + gallery.length) % gallery.length;
    const selected = gallery[currentIndex];
    const originalSource = selected.currentSrc || selected.src;
    image.src = originalSource;
    image.alt = selected.alt;
    setZoom(false);
    counter.textContent = `${currentIndex + 1} / ${gallery.length}`;
    const multiple = gallery.length > 1;
    counter.hidden = !multiple;
    previousButton.hidden = !multiple;
    nextButton.hidden = !multiple;
  }

  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element)) return;
    const trigger = event.target.closest(".img-trigger");
    const selected = trigger?.querySelector("img");
    if (!selected || dialog.open) return;

    const row = selected.closest(".img-row");
    if (!row) return;
    gallery = Array.from(row.querySelectorAll(".img-row-item img"));
    activatedImage = trigger;
    showImage(gallery.indexOf(selected));
    dialog.showModal();
    closeButton.focus();
  });

  previousButton.addEventListener("click", () => showImage(currentIndex - 1));
  nextButton.addEventListener("click", () => showImage(currentIndex + 1));
  closeButton.addEventListener("click", () => dialog.close());
  zoomButton.addEventListener("click", () => setZoom(!zoomed));
  image.addEventListener("load", positionImage);
  window.addEventListener("resize", positionImage);

  viewport.addEventListener("pointerdown", (event) => {
    if (!zoomed || activePointer !== null || event.button !== 0) return;
    activePointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
    viewport.setPointerCapture(event.pointerId);
    viewport.classList.add("is-dragging");
    event.preventDefault();
  });
  viewport.addEventListener("pointermove", (event) => {
    if (!activePointer || activePointer.id !== event.pointerId) return;
    offsetX += event.clientX - activePointer.x;
    offsetY += event.clientY - activePointer.y;
    activePointer.x = event.clientX;
    activePointer.y = event.clientY;
    positionImage();
  });
  function stopDragging(event) {
    if (activePointer?.id !== event.pointerId) return;
    activePointer = null;
    viewport.classList.remove("is-dragging");
  }
  viewport.addEventListener("pointerup", stopDragging);
  viewport.addEventListener("pointercancel", stopDragging);

  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });

  dialog.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      showImage(currentIndex - 1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      showImage(currentIndex + 1);
    } else if (event.key === "Tab") {
      const controls = Array.from(dialog.querySelectorAll("a[href], button:not([hidden])"));
      const first = controls[0];
      const last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  dialog.addEventListener("close", () => {
    setZoom(false);
    image.removeAttribute("src");
    if (activatedImage?.isConnected) activatedImage.focus();
    activatedImage = null;
    gallery = [];
  });
})();
