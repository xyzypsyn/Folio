(() => {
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
