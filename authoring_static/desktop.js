(() => {
  const sidebarToggle = document.querySelector("#desktop-sidebar-toggle");
  const sidebar = document.querySelector("#desktop-sidebar");
  const workspace = document.body;

  if (sidebarToggle && sidebar && workspace) {
    let collapsed = false;
    try {
      collapsed = localStorage.getItem("folio-sidebar-collapsed") === "true";
    } catch {
      // Keep the sidebar usable when storage is unavailable.
    }

    const updateSidebar = () => {
      workspace.classList.toggle("desktop-sidebar-collapsed", collapsed);
      const label = collapsed ? "Show project sidebar" : "Collapse project sidebar";
      sidebarToggle.setAttribute("aria-expanded", String(!collapsed));
      sidebarToggle.setAttribute("aria-label", label);
      sidebarToggle.title = label;
      const text = sidebarToggle.querySelector(".sr-only");
      if (text) text.textContent = label;
    };

    updateSidebar();
    sidebarToggle.addEventListener("click", () => {
      collapsed = !collapsed;
      updateSidebar();
      try {
        localStorage.setItem("folio-sidebar-collapsed", String(collapsed));
      } catch {
        // The current page's state still updates without storage.
      }
    });
  }

  const filter = document.querySelector("#desktop-post-filter");
  const postList = document.querySelector(".desktop-post-list");
  const loadPosts = document.querySelector(".desktop-load-posts");
  const postLoadStatus = document.querySelector(".desktop-post-load-status");
  if (!postList) return;

  let activeQuery = "";
  let requestNumber = 0;
  const makePostRow = (post) => {
    const row = document.createElement("li");
    row.dataset.postSlug = post.slug;
    row.dataset.postSearch = `${post.title} ${post.slug} ${post.summary || ""}`.toLocaleLowerCase();
    const link = document.createElement("a");
    link.href = `/edit/${encodeURIComponent(post.slug)}?desktop=1`;
    if (window.location.pathname === `/edit/${post.slug}`) link.setAttribute("aria-current", "page");
    const title = document.createElement("span");
    title.className = "desktop-post-title";
    title.textContent = post.title;
    const status = document.createElement("span");
    status.className = `post-status post-status--${post.status}`;
    status.textContent = post.status;
    link.append(title, status);
    row.append(link);
    return row;
  };

  async function appendPostPage(offset, query, replace) {
    const params = new URLSearchParams({ offset: String(offset) });
    if (query) params.set("q", query);
    const response = await fetch(`/api/desktop/posts?${params}`);
    if (!response.ok) throw new Error(`Could not load posts (${response.status}).`);
    const result = await response.json();
    if (replace) postList.replaceChildren();
    const known = new Set([...postList.querySelectorAll("li[data-post-slug]")].map((row) => row.dataset.postSlug));
    for (const post of result.posts) {
      if (!known.has(post.slug)) postList.append(makePostRow(post));
    }
    postList.dataset.nextOffset = result.next_offset ?? "";
    if (loadPosts) loadPosts.hidden = result.next_offset === null;
    if (!postList.querySelector("li[data-post-slug]")) {
      const empty = document.createElement("li");
      empty.className = "desktop-empty-posts";
      empty.textContent = query ? "No posts match this search." : "No posts yet. Start with a new post.";
      postList.append(empty);
    }
    return result;
  }

  async function loadOlderPosts() {
    const nextOffset = postList.dataset.nextOffset;
    if (nextOffset === "" || !loadPosts || loadPosts.disabled) return;
    loadPosts.disabled = true;
    if (postLoadStatus) postLoadStatus.textContent = "Loading older posts…";
    try {
      const result = await appendPostPage(Number(nextOffset), activeQuery, false);
      if (postLoadStatus) postLoadStatus.textContent = result.next_offset === null ? "All matching posts loaded." : "More posts loaded.";
    } catch (error) {
      if (postLoadStatus) postLoadStatus.textContent = error.message;
    } finally {
      loadPosts.disabled = false;
    }
  }

  loadPosts?.addEventListener("click", loadOlderPosts);
  if (loadPosts && "IntersectionObserver" in window) {
    const sidebarScroll = sidebar || document.querySelector(".desktop-sidebar-context");
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) loadOlderPosts();
    }, { root: sidebarScroll, rootMargin: "120px 0px" });
    observer.observe(loadPosts);
  }

  if (filter) {
    let debounce = null;
    filter.addEventListener("input", () => {
      clearTimeout(debounce);
      debounce = setTimeout(async () => {
        activeQuery = filter.value.trim();
        const currentRequest = ++requestNumber;
        if (loadPosts) loadPosts.disabled = true;
        if (postLoadStatus) postLoadStatus.textContent = "Searching posts…";
        try {
          const result = await appendPostPage(0, activeQuery, true);
          if (currentRequest !== requestNumber) return;
          if (postLoadStatus) postLoadStatus.textContent = `${result.total} matching post${result.total === 1 ? "" : "s"}.`;
        } catch (error) {
          if (currentRequest === requestNumber && postLoadStatus) postLoadStatus.textContent = error.message;
        } finally {
          if (currentRequest === requestNumber && loadPosts) loadPosts.disabled = false;
        }
      }, 180);
    });
  }
})();
