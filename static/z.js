(() => {
  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element)) return;
    const button = event.target.closest(".document-expand-toggle");
    if (!button) return;
    const content = button.previousElementSibling;
    if (!content?.matches(".document-content")) return;
    const expanded = button.getAttribute("aria-expanded") !== "true";
    content.classList.toggle("document-content--collapsed", !expanded);
    button.setAttribute("aria-expanded", String(expanded));
    button.textContent = expanded ? "Show less" : "Read more";
  });

  const mediaSession = navigator.mediaSession || null;
  let activeAudio = null;

  function describeAudio(player) {
    const track = player.closest(".audio-track");
    const post = player.closest(".post");
    const postTitle = post?.querySelector(".post-title")?.textContent.trim() || "";
    const siteTitle = document.querySelector(".site-name")?.textContent.trim()
      || document.title;
    const tracksInGroup = track?.parentElement?.querySelectorAll("audio") || [];
    const trackNumber = Array.from(tracksInGroup).indexOf(player) + 1;
    const label = track?.querySelector(".audio-track-title")?.textContent.trim();
    return {
      title: label || (tracksInGroup.length > 1 ? `Track ${trackNumber}` : postTitle || "Audio track"),
      artist: siteTitle,
      album: postTitle || siteTitle,
    };
  }

  function updateAudioPosition(player) {
    if (!mediaSession?.setPositionState || player !== activeAudio) return;
    if (!Number.isFinite(player.duration) || player.duration <= 0) return;
    try {
      mediaSession.setPositionState({
        duration: player.duration,
        playbackRate: Number.isFinite(player.playbackRate) ? player.playbackRate : 1,
        position: Math.min(player.currentTime || 0, player.duration),
      });
    } catch {
      // Some browsers reject position state while metadata is still loading.
    }
  }

  function updateAudioSession(player, state) {
    activeAudio = player;
    if (!mediaSession) return;
    try {
      mediaSession.playbackState = state;
    } catch {
      // Keep audio playback working if a browser exposes only part of Media Session.
    }
    if (player && "MediaMetadata" in window) {
      try {
        mediaSession.metadata = new MediaMetadata(describeAudio(player));
      } catch {
        mediaSession.metadata = null;
      }
      updateAudioPosition(player);
    }
  }

  function registerAudioAction(action, handler) {
    if (!mediaSession?.setActionHandler) return;
    try {
      mediaSession.setActionHandler(action, handler);
    } catch {
      // Media Session actions vary across browsers and operating systems.
    }
  }

  registerAudioAction("play", () => {
    const playback = activeAudio?.play();
    playback?.catch(() => {});
  });
  registerAudioAction("pause", () => activeAudio?.pause());
  registerAudioAction("stop", () => {
    if (!activeAudio) return;
    activeAudio.pause();
    activeAudio.currentTime = 0;
    updateAudioPosition(activeAudio);
  });
  registerAudioAction("seekbackward", (details) => {
    if (!activeAudio) return;
    const seekOffset = Number.isFinite(details?.seekOffset) && details.seekOffset > 0
      ? details.seekOffset : 10;
    activeAudio.currentTime = Math.max(0, activeAudio.currentTime - seekOffset);
  });
  registerAudioAction("seekforward", (details) => {
    if (!activeAudio) return;
    const seekOffset = Number.isFinite(details?.seekOffset) && details.seekOffset > 0
      ? details.seekOffset : 10;
    const upperBound = Number.isFinite(activeAudio.duration)
      ? activeAudio.duration : activeAudio.currentTime + seekOffset;
    activeAudio.currentTime = Math.min(upperBound, activeAudio.currentTime + seekOffset);
  });
  registerAudioAction("seekto", (details) => {
    if (!activeAudio || !Number.isFinite(details?.seekTime)) return;
    if (details.fastSeek && typeof activeAudio.fastSeek === "function") activeAudio.fastSeek(details.seekTime);
    else activeAudio.currentTime = details.seekTime;
  });

  document.addEventListener("play", (event) => {
    if (!(event.target instanceof HTMLAudioElement)) return;
    updateAudioSession(event.target, "playing");
    document.querySelectorAll("audio").forEach((player) => {
      if (player !== event.target) player.pause();
    });
  }, true);

  document.addEventListener("pause", (event) => {
    if (event.target === activeAudio) updateAudioSession(activeAudio, "paused");
  }, true);

  document.addEventListener("timeupdate", (event) => {
    if (event.target === activeAudio) updateAudioPosition(activeAudio);
  }, true);

  document.addEventListener("ended", (event) => {
    if (!(event.target instanceof HTMLAudioElement)) return;
    if (event.target === activeAudio) updateAudioSession(activeAudio, "paused");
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
  const zoomLevel = dialog.querySelector(".lightbox-zoom-level");
  const closeButton = dialog.querySelector(".lightbox-close");
  const previousButton = dialog.querySelector(".lightbox-prev");
  const nextButton = dialog.querySelector(".lightbox-next");
  let gallery = [];
  let currentIndex = 0;
  let activatedImage = null;
  let fitScale = 1;
  let scale = 1;
  let offsetX = 0;
  let offsetY = 0;
  const pointers = new Map();
  let gesture = null;

  function clampScale(nextScale) {
    return Math.max(fitScale, Math.min(1, nextScale));
  }

  function isZoomed() {
    return scale > fitScale + 0.001;
  }

  function updateImagePosition() {
    if (!image.naturalWidth) return;
    const renderedWidth = image.naturalWidth * scale;
    const renderedHeight = image.naturalHeight * scale;
    if (renderedWidth <= viewport.clientWidth) {
      offsetX = (viewport.clientWidth - renderedWidth) / 2;
    } else {
      offsetX = Math.max(viewport.clientWidth - renderedWidth, Math.min(0, offsetX));
    }
    if (renderedHeight <= viewport.clientHeight) {
      offsetY = (viewport.clientHeight - renderedHeight) / 2;
    } else {
      offsetY = Math.max(viewport.clientHeight - renderedHeight, Math.min(0, offsetY));
    }
    const zoomed = isZoomed();
    dialog.classList.toggle("is-zoomed", zoomed);
    image.style.width = `${renderedWidth}px`;
    image.style.height = `${renderedHeight}px`;
    image.style.transform = `translate(${offsetX}px, ${offsetY}px)`;
    image.classList.add("is-positioned");
    zoomLevel.textContent = `${Math.round(scale * 100)}%`;
  }

  function setScaleAround(nextScale, pointX, pointY) {
    if (!image.naturalWidth) return;
    const oldScale = scale;
    const anchorX = (pointX - offsetX) / oldScale;
    const anchorY = (pointY - offsetY) / oldScale;
    scale = clampScale(nextScale);
    offsetX = pointX - anchorX * scale;
    offsetY = pointY - anchorY * scale;
    updateImagePosition();
  }

  function resetZoom() {
    if (!image.naturalWidth) return;
    fitScale = Math.min(
      1,
      viewport.clientWidth / image.naturalWidth,
      viewport.clientHeight / image.naturalHeight,
    );
    scale = fitScale;
    offsetX = 0;
    offsetY = 0;
    pointers.clear();
    gesture = null;
    viewport.classList.remove("is-dragging");
    updateImagePosition();
  }

  function pointInViewport(clientX, clientY) {
    const bounds = viewport.getBoundingClientRect();
    return { x: clientX - bounds.left, y: clientY - bounds.top };
  }

  function pointerCenter() {
    const active = Array.from(pointers.values());
    return {
      x: (active[0].x + active[1].x) / 2,
      y: (active[0].y + active[1].y) / 2,
    };
  }

  function pointerDistance() {
    const active = Array.from(pointers.values());
    return Math.hypot(active[0].x - active[1].x, active[0].y - active[1].y);
  }

  function beginGesture() {
    const active = Array.from(pointers.values());
    viewport.classList.toggle("is-dragging", active.length === 1 && isZoomed());
    if (active.length > 1) {
      const center = pointerCenter();
      const point = pointInViewport(center.x, center.y);
      gesture = {
        type: "pinch",
        distance: Math.max(1, pointerDistance()),
        scale,
        anchorX: (point.x - offsetX) / scale,
        anchorY: (point.y - offsetY) / scale,
      };
    } else if (active.length === 1) {
      gesture = {
        type: "pan",
        x: active[0].x,
        y: active[0].y,
        offsetX,
        offsetY,
      };
    }
  }

  function showImage(index) {
    if (!gallery.length) return;
    currentIndex = (index + gallery.length) % gallery.length;
    const selected = gallery[currentIndex];
    const originalSource = selected.currentSrc || selected.src;
    image.src = originalSource;
    image.alt = selected.alt;
    scale = 1;
    fitScale = 1;
    offsetX = 0;
    offsetY = 0;
    pointers.clear();
    gesture = null;
    dialog.classList.remove("is-zoomed");
    image.style.width = "";
    image.style.height = "";
    image.style.transform = "";
    image.classList.remove("is-positioned");
    zoomLevel.textContent = "";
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
    if (image.complete && image.naturalWidth) resetZoom();
    closeButton.focus();
  });

  previousButton.addEventListener("click", () => showImage(currentIndex - 1));
  nextButton.addEventListener("click", () => showImage(currentIndex + 1));
  closeButton.addEventListener("click", () => dialog.close());
  image.addEventListener("load", resetZoom);

  viewport.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    viewport.setPointerCapture(event.pointerId);
    beginGesture();
    event.preventDefault();
  });
  viewport.addEventListener("pointermove", (event) => {
    if (!pointers.has(event.pointerId)) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const active = Array.from(pointers.values());
    if (active.length > 1 && gesture?.type === "pinch") {
      const centerInWindow = pointerCenter();
      const center = pointInViewport(centerInWindow.x, centerInWindow.y);
      scale = clampScale(gesture.scale * pointerDistance() / gesture.distance);
      offsetX = center.x - gesture.anchorX * scale;
      offsetY = center.y - gesture.anchorY * scale;
      updateImagePosition();
    } else if (active.length === 1 && gesture?.type === "pan") {
      offsetX = gesture.offsetX + active[0].x - gesture.x;
      offsetY = gesture.offsetY + active[0].y - gesture.y;
      updateImagePosition();
    }
  });
  function stopDragging(event) {
    if (!pointers.has(event.pointerId)) return;
    pointers.delete(event.pointerId);
    beginGesture();
  }
  viewport.addEventListener("pointerup", stopDragging);
  viewport.addEventListener("pointercancel", stopDragging);
  viewport.addEventListener("wheel", (event) => {
    if (!image.naturalWidth) return;
    event.preventDefault();
    const point = pointInViewport(event.clientX, event.clientY);
    setScaleAround(scale * Math.exp(-event.deltaY * 0.0015), point.x, point.y);
  }, { passive: false });

  window.addEventListener("resize", () => {
    if (!dialog.open || !image.naturalWidth) return;
    const previousFitScale = fitScale;
    fitScale = Math.min(
      1,
      viewport.clientWidth / image.naturalWidth,
      viewport.clientHeight / image.naturalHeight,
    );
    if (scale <= previousFitScale + 0.001) scale = fitScale;
    else scale = clampScale(scale);
    updateImagePosition();
  });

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
    } else if (event.key === "0") {
      event.preventDefault();
      resetZoom();
    } else if (event.key === "+" || event.key === "=") {
      event.preventDefault();
      setScaleAround(scale * 1.2, viewport.clientWidth / 2, viewport.clientHeight / 2);
    } else if (event.key === "-") {
      event.preventDefault();
      setScaleAround(scale / 1.2, viewport.clientWidth / 2, viewport.clientHeight / 2);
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
    dialog.classList.remove("is-zoomed");
    viewport.classList.remove("is-dragging");
    pointers.clear();
    gesture = null;
    image.removeAttribute("src");
    if (activatedImage?.isConnected) activatedImage.focus();
    activatedImage = null;
    gallery = [];
  });
})();
