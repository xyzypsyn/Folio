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
  if (!filter) return;
  const rows = [...document.querySelectorAll(".desktop-post-list li[data-post-search]")];
  filter.addEventListener("input", () => {
    const query = filter.value.trim().toLocaleLowerCase();
    let visible = 0;
    for (const row of rows) {
      const matches = row.dataset.postSearch.includes(query);
      row.hidden = !matches;
      if (matches) visible += 1;
    }
    let empty = document.querySelector(".desktop-filter-empty");
    if (!empty) {
      empty = document.createElement("li");
      empty.className = "desktop-empty-posts desktop-filter-empty";
      empty.textContent = "No posts match this search.";
      filter.closest(".desktop-sidebar-context").querySelector(".desktop-post-list").append(empty);
    }
    empty.hidden = !query || visible > 0;
  });
})();
