(() => {
  const main = document.querySelector(".desktop-stream-main");
  const stream = document.querySelector("#desktop-post-stream");
  const loadButton = document.querySelector("#desktop-stream-load-more");
  const loadStatus = document.querySelector("#desktop-stream-load-status");
  const navigationStatus = document.querySelector(".stream-navigation-status");
  const sidebarList = document.querySelector(".desktop-post-list");
  const dirtyFrames = new Set();
  const pageSize = 8;
  let allowNavigation = false;
  let activeCard = null;
  window.__folioHasUnsavedStreamPosts = false;
  if (!main || !stream) return;

  function announce(text) {
    if (navigationStatus) navigationStatus.textContent = text;
  }

  function formatTimestamp(value) {
    const date = new Date(value);
    if (Number.isNaN(date.valueOf())) return value;
    const formatted = new Intl.DateTimeFormat(undefined, {
      timeZone: "UTC", month: "short", day: "2-digit", year: "numeric",
      hour: "2-digit", minute: "2-digit", hour12: false,
    }).format(date);
    return `${formatted} UTC`;
  }

  function cardFor(slug) {
    return [...stream.querySelectorAll(".stream-post")].find((card) => card.dataset.postSlug === slug);
  }

  function selectSidebarPost(slug) {
    sidebarList?.querySelectorAll("a[aria-current]").forEach((link) => link.removeAttribute("aria-current"));
    if (!slug) return;
    const link = sidebarList?.querySelector(`[data-post-slug="${CSS.escape(slug)}"] a`);
    link?.setAttribute("aria-current", "page");
  }

  function addSidebarPost(post) {
    if (!sidebarList || sidebarList.querySelector(`[data-post-slug="${CSS.escape(post.slug)}"]`)) return;
    const row = document.createElement("li");
    row.dataset.postSlug = post.slug;
    row.dataset.postSearch = `${post.title} ${post.slug} ${post.summary || ""}`.toLocaleLowerCase();
    const link = document.createElement("a");
    link.href = `/edit/${encodeURIComponent(post.slug)}?desktop=1`;
    const title = document.createElement("span");
    title.className = "desktop-post-title";
    title.textContent = post.title;
    const state = document.createElement("span");
    state.className = `post-status post-status--${post.status}`;
    state.textContent = post.status;
    link.append(title, state);
    row.append(link);
    sidebarList.prepend(row);
  }

  function positionCard(card) {
    const cards = [...stream.querySelectorAll(".stream-post")].filter(
      (candidate) => candidate !== card,
    );
    cards.push(card);
    cards.sort((a, b) => {
      const timeA = Date.parse(a.dataset.postTimestamp || "") || 0;
      const timeB = Date.parse(b.dataset.postTimestamp || "") || 0;
      if (a.dataset.new === "true" && a.dataset.postSlug === "") return -1;
      if (b.dataset.new === "true" && b.dataset.postSlug === "") return 1;
      return timeB - timeA || (a.dataset.postSlug || "").localeCompare(b.dataset.postSlug || "");
    });
    const nextCard = cards[cards.indexOf(card) + 1] || null;
    const insertionPoint = nextCard || (
      loadButton?.parentElement === stream ? loadButton : null
    );
    if (card.parentElement === stream && card.nextElementSibling === insertionPoint) return;
    stream.insertBefore(card, insertionPoint);
  }

  function shouldKeepEditorOpen(card, frame) {
    const mainRect = main.getBoundingClientRect();
    const cardRect = card.getBoundingClientRect();
    const visible = cardRect.bottom > mainRect.top && cardRect.top < mainRect.bottom;
    return card.dataset.new === "true" || card.dataset.nearby === "true" ||
      visible || card === activeCard || dirtyFrames.has(frame);
  }

  function preserveScrollAnchor(card, update) {
    const mainRect = main.getBoundingClientRect();
    const point = mainRect.top + Math.min(180, mainRect.height * 0.2);
    const anchor = [...stream.querySelectorAll(".stream-post")]
      .map((candidate) => ({ candidate, rect: candidate.getBoundingClientRect() }))
      .filter(({ rect }) => rect.bottom > mainRect.top && rect.top < mainRect.bottom)
      .sort((a, b) => Math.min(Math.abs(a.rect.top - point), Math.abs(a.rect.bottom - point)) -
        Math.min(Math.abs(b.rect.top - point), Math.abs(b.rect.bottom - point)))[0]?.candidate;
    const anchorTop = anchor?.getBoundingClientRect().top;
    update();
    if (anchor && Number.isFinite(anchorTop)) {
      const shift = anchor.getBoundingClientRect().top - anchorTop;
      if (Math.abs(shift) > 0.5) main.scrollTop += shift;
    }
  }

  function collapseCard(card) {
    const frame = card.querySelector("iframe");
    const collapsedPanel = card.querySelector(".stream-post-collapsed");
    if (!frame || !collapsedPanel || shouldKeepEditorOpen(card, frame) || frame.dataset.unloaded === "true") return;
    frame.dataset.editorUrl ||= frame.getAttribute("src") || "";
    preserveScrollAnchor(card, () => {
      frame.hidden = true;
      frame.dataset.unloaded = "true";
      frame.removeAttribute("src");
      collapsedPanel.hidden = false;
    });
  }

  function reopenCard(card, focus = false) {
    const frame = card.querySelector("iframe");
    const collapsedPanel = card.querySelector(".stream-post-collapsed");
    if (!frame) return null;
    preserveScrollAnchor(card, () => {
      if (collapsedPanel) collapsedPanel.hidden = true;
      frame.hidden = false;
      if (frame.dataset.unloaded === "true") {
        frame.dataset.unloaded = "false";
        if (focus) card.dataset.focusRequested = "true";
        frame.setAttribute("src", frame.dataset.editorUrl);
      }
    });
    return frame;
  }

  function watchCard(card) {
    const frame = card.querySelector("iframe");
    if (!frame) return;
    frame.dataset.editorUrl ||= frame.getAttribute("src") || "";
    frame.addEventListener("load", () => {
      if (frame.dataset.unloaded === "true") return;
      frame.contentWindow?.postMessage({ source: "folio-stream", action: "measure" }, location.origin);
      if (card.dataset.focusRequested === "true") {
        card.removeAttribute("data-focus-requested");
        frame.contentWindow?.postMessage({ source: "folio-stream", action: "focus" }, location.origin);
      }
    });
    let collapsedPanel = card.querySelector(".stream-post-collapsed");
    if (!collapsedPanel) {
      collapsedPanel = document.createElement("div");
      collapsedPanel.className = "stream-post-collapsed";
      collapsedPanel.hidden = true;
      const description = document.createElement("span");
      description.textContent = "Saved editor closed to keep the Posts page compact.";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = "Reopen editor";
      button.addEventListener("click", () => focusCard(card));
      collapsedPanel.append(description, button);
      card.insertBefore(collapsedPanel, frame);
    } else {
      collapsedPanel.querySelector("button")?.addEventListener("click", () => focusCard(card));
    }
    if (cardObserver) cardObserver.observe(card);
  }

  const cardObserver = "IntersectionObserver" in window
    ? new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          const card = entry.target;
          card.dataset.nearby = String(entry.isIntersecting);
          if (entry.isIntersecting) {
            const frame = card.querySelector("iframe");
            if (frame?.dataset.unloaded === "true") reopenCard(card);
          } else {
            collapseCard(card);
          }
        });
      }, { root: main, rootMargin: "800px 0px" })
    : null;

  function updateActiveCard() {
    const mainRect = main.getBoundingClientRect();
    const anchor = mainRect.top + Math.min(180, mainRect.height * 0.2);
    const cards = [...stream.querySelectorAll(".stream-post")];
    let selected = null;
    let closestDistance = Infinity;
    cards.forEach((card) => {
      const rect = card.getBoundingClientRect();
      if (rect.top <= anchor && rect.bottom >= anchor) {
        selected = card;
        closestDistance = 0;
      } else if (closestDistance > 0) {
        const distance = Math.min(Math.abs(rect.top - anchor), Math.abs(rect.bottom - anchor));
        if (distance < closestDistance) {
          selected = card;
          closestDistance = distance;
        }
      }
    });
    if (selected) {
      activeCard = selected;
      const frame = selected.querySelector("iframe");
      if (frame?.dataset.unloaded === "true") reopenCard(selected);
    }
    cards.forEach((card) => {
      const frame = card.querySelector("iframe");
      if (frame) collapseCard(card);
    });
  }

  let activeCardUpdatePending = false;
  main.addEventListener("scroll", () => {
    if (activeCardUpdatePending) return;
    activeCardUpdatePending = true;
    requestAnimationFrame(() => {
      activeCardUpdatePending = false;
      updateActiveCard();
    });
  }, { passive: true });

  function createCard(post = null) {
    const slug = post?.slug || "";
    const titleText = post?.title || "New post";
    const card = document.createElement("article");
    card.className = "stream-post";
    card.dataset.postSlug = slug;
    card.dataset.postTimestamp = post?.timestamp || new Date().toISOString();
    if (!post) card.dataset.new = "true";

    const header = document.createElement("header");
    header.className = "stream-post-header";
    const title = document.createElement("h2");
    title.textContent = titleText;
    const time = document.createElement("time");
    time.dateTime = card.dataset.postTimestamp;
    time.textContent = post?.display_timestamp || (post?.timestamp ? formatTimestamp(post.timestamp) : "Unsaved post");
    const initialStatus = post?.status || "draft";
    const state = document.createElement("span");
    state.className = `post-status post-status--${initialStatus}`;
    state.textContent = initialStatus;
    const saveState = document.createElement("span");
    saveState.className = "stream-post-save-state";
    saveState.setAttribute("role", "status");
    saveState.textContent = "Unsaved post";
    header.append(title, time, saveState, state);

    const frame = document.createElement("iframe");
    frame.className = "stream-post-editor";
    frame.title = `Edit ${titleText}`;
    frame.src = `/desktop/editor/${slug ? encodeURIComponent(slug) : "new"}?desktop=1&stream=1`;
    frame.dataset.editorUrl = frame.src;
    frame.loading = "lazy";
    card.append(header, frame);
    watchCard(card);
    positionCard(card);
    return card;
  }

  function focusCard(card) {
    if (!card) return;
    activeCard = card;
    selectSidebarPost(card.dataset.postSlug);
    card.scrollIntoView({ behavior: "smooth", block: "start" });
    const frame = reopenCard(card, true);
    if (!frame) return;
    if (frame?.contentDocument?.readyState !== "complete") {
      card.dataset.focusRequested = "true";
    } else {
      frame.contentWindow?.postMessage({ source: "folio-stream", action: "focus" }, location.origin);
    }
    frame?.focus();
  }

  async function focusPost(slug) {
    const existing = cardFor(slug);
    if (existing) {
      focusCard(existing);
      return;
    }
    announce("Loading selected post…");
    try {
      const response = await fetch(`/api/desktop/posts/${encodeURIComponent(slug)}`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not load the selected post.");
      focusCard(createCard(result.post));
      announce(`Loaded and focused ${result.post.title}.`);
    } catch (error) {
      announce(error.message || "Could not load the selected post.");
    }
  }

  function createNewPost() {
    document.querySelector(".desktop-stream-empty")?.remove();
    const card = createCard();
    focusCard(card);
    announce("New post editor ready. Add content, then save it.");
  }

  function showEmptyState() {
    if (stream.querySelector(".stream-post") || document.querySelector(".desktop-stream-empty")) return;
    const empty = document.createElement("section");
    empty.className = "desktop-stream-empty";
    const heading = document.createElement("h2");
    heading.textContent = "No posts yet";
    const description = document.createElement("p");
    description.textContent = "Create a post. It will open here without a starter text item.";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "primary";
    button.textContent = "Create a post";
    button.addEventListener("click", createNewPost);
    empty.append(heading, description, button);
    main.insertBefore(empty, loadButton);
  }

  document.querySelector("#desktop-new-post")?.addEventListener("click", createNewPost);
  document.querySelector("[data-new-post]")?.addEventListener("click", createNewPost);

  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element)) return;
    const newPostLink = event.target.closest(".desktop-new-post");
    if (newPostLink) {
      event.preventDefault();
      createNewPost();
      return;
    }
    const link = event.target.closest(".desktop-post-list a");
    if (!link) return;
    const match = link.pathname.match(/^\/edit\/([^/]+)$/);
    if (!match) return;
    event.preventDefault();
    focusPost(decodeURIComponent(match[1]));
  }, true);

  window.addEventListener("message", (event) => {
    if (event.origin !== location.origin || event.data?.source !== "folio-stream-editor") return;
    const frame = [...stream.querySelectorAll("iframe")].find((candidate) => candidate.contentWindow === event.source);
    const card = frame?.closest(".stream-post");
    if (!card) return;
    if (event.data.action === "discard-new" || event.data.action === "deleted") {
      const wasNew = card.dataset.new === "true";
      if (event.data.action === "discard-new" && !wasNew) return;
      if (event.data.action === "deleted" && wasNew) return;
      const slug = card.dataset.postSlug;
      dirtyFrames.delete(frame);
      window.__folioHasUnsavedStreamPosts = dirtyFrames.size > 0;
      if (event.data.action === "deleted" && slug) {
        sidebarList?.querySelector(`[data-post-slug="${CSS.escape(slug)}"]`)?.remove();
      }
      cardObserver?.unobserve(card);
      if (activeCard === card) activeCard = null;
      card.remove();
      showEmptyState();
      announce(event.data.action === "deleted" ? "Post and its owned media were deleted." : "Unsaved new post discarded.");
      return;
    }
    if (event.data.focused) {
      activeCard = card;
      selectSidebarPost(event.data.slug || "");
    }
    if (Number.isFinite(event.data.height)) {
      preserveScrollAnchor(card, () => {
        frame.style.height = `${Math.max(300, Math.ceil(event.data.height))}px`;
      });
    }
    const saveState = card.querySelector(".stream-post-save-state");
    const title = card.querySelector("h2");
    const time = card.querySelector("time");
    const state = card.querySelector(".post-status");
    if (typeof event.data.dirty === "boolean") {
      if (event.data.dirty) dirtyFrames.add(frame);
      else dirtyFrames.delete(frame);
      window.__folioHasUnsavedStreamPosts = dirtyFrames.size > 0;
      saveState.textContent = event.data.dirty ? "Unsaved changes" : (!event.data.slug ? "New post" : "Saved");
      saveState.dataset.state = event.data.dirty ? "busy" : "success";
    }
    if (event.data.title) {
      title.textContent = event.data.title;
      frame.title = `Edit ${event.data.title}`;
    }
    if (event.data.timestamp) {
      card.dataset.postTimestamp = event.data.timestamp;
      time.dateTime = event.data.timestamp;
      time.textContent = formatTimestamp(event.data.timestamp);
    }
    if (event.data.status) {
      state.className = `post-status post-status--${event.data.status}`;
      state.textContent = event.data.status;
    }
    if (event.data.summary) card.dataset.postSummary = event.data.summary;
    if (event.data.slug) {
      card.dataset.postSlug = event.data.slug;
      delete card.dataset.new;
      addSidebarPost({
        slug: event.data.slug,
        title: event.data.title || title.textContent,
        status: event.data.status || "draft",
        summary: event.data.summary || "",
      });
      const sidebarLink = sidebarList?.querySelector(`[data-post-slug="${CSS.escape(event.data.slug)}"] a`);
      if (sidebarLink) {
        sidebarLink.href = `/edit/${encodeURIComponent(event.data.slug)}?desktop=1`;
        const sidebarTitle = sidebarLink.querySelector(".desktop-post-title");
        const sidebarState = sidebarLink.querySelector(".post-status");
        if (sidebarTitle) sidebarTitle.textContent = event.data.title || event.data.slug;
        if (sidebarState) {
          sidebarState.textContent = event.data.status || "draft";
          sidebarState.className = `post-status post-status--${event.data.status || "draft"}`;
        }
        const sidebarRow = sidebarLink.closest("li");
        if (sidebarRow) sidebarRow.dataset.postSearch = `${event.data.title || event.data.slug} ${event.data.slug} ${event.data.summary || ""}`.toLocaleLowerCase();
      }
    }
    if (event.data.saved) {
      positionCard(card);
      collapseCard(card);
    }
  });

  document.addEventListener("click", (event) => {
    const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
    if (!anchor || anchor.closest(".desktop-post-list")) return;
    if (!dirtyFrames.size || anchor.target || event.defaultPrevented) return;
    const target = new URL(anchor.href, location.href);
    if (target.origin !== location.origin || target.pathname === location.pathname) return;
    if (!window.confirm("You have unsaved post changes. Leave this workspace and discard them?")) {
      event.preventDefault();
      event.stopImmediatePropagation();
    } else {
      allowNavigation = true;
    }
  }, true);

  window.addEventListener("beforeunload", (event) => {
    if (!dirtyFrames.size || allowNavigation) return;
    event.preventDefault();
    event.returnValue = "";
  });

  async function loadOlder() {
    const offset = stream.dataset.nextOffset;
    if (!offset || loadButton.disabled) return;
    loadButton.disabled = true;
    loadStatus.textContent = "Loading older posts…";
    try {
      const response = await fetch(`/api/desktop/posts?offset=${encodeURIComponent(offset)}&limit=${pageSize}`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not load older posts.");
      const existing = new Set([...stream.querySelectorAll(".stream-post")].map((card) => card.dataset.postSlug).filter(Boolean));
      result.posts.forEach((post) => {
        if (!existing.has(post.slug)) {
          const card = createCard(post);
          const saveState = card.querySelector(".stream-post-save-state");
          saveState.textContent = "Saved";
          card.querySelector("iframe").loading = "lazy";
        }
      });
      stream.dataset.nextOffset = result.next_offset ?? "";
      loadButton.hidden = result.next_offset === null;
      loadStatus.textContent = result.next_offset === null ? "All posts loaded." : `Loaded ${result.posts.length} older post(s).`;
    } catch (error) {
      loadStatus.textContent = error.message || "Could not load older posts.";
    } finally {
      loadButton.disabled = false;
    }
  }

  loadButton?.addEventListener("click", loadOlder);
  if (loadButton && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) loadOlder();
    }, { root: main, rootMargin: "240px 0px" });
    observer.observe(loadButton);
  }

  const focusSlug = main.dataset.focusSlug;
  stream.querySelectorAll(".stream-post").forEach(watchCard);
  updateActiveCard();
  if (focusSlug) focusPost(focusSlug);
  if (main.dataset.createNew === "true") createNewPost();
})();
