(() => {
  const section = document.querySelector("#guestbook-inbox-stream");
  if (!section) return;

  const progress = document.querySelector("#guestbook-inbox-progress");
  const results = document.querySelector("#guestbook-inbox-records");
  const csrfToken = document.querySelector('input[name="csrf_token"]')?.value || "";
  const page = Number(section.dataset.page || "1");

  function makeAction(entry, action, label, needsConfirmation) {
    const form = document.createElement("form");
    form.action = "/guestbook-inbox/action";
    form.method = "post";
    for (const [name, value] of Object.entries({
      csrf_token: csrfToken, desktop: "1", id: entry.id, action,
    })) {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      input.value = value;
      form.append(input);
    }
    if (needsConfirmation) {
      const confirmation = document.createElement("label");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.name = "confirm";
      checkbox.value = "yes";
      checkbox.required = true;
      confirmation.append(checkbox,
        " I understand this private message may be deleted 30 days after I mark it handled.");
      form.append(confirmation);
    }
    const button = document.createElement("button");
    button.type = "submit";
    button.textContent = label;
    form.append(button);
    return form;
  }

  function render(entries, hasNext) {
    results.replaceChildren();
    for (const entry of entries) {
      const article = document.createElement("article");
      article.className = "panel-card submission-record";
      const heading = document.createElement("h2");
      heading.textContent = entry.name;
      const details = document.createElement("p");
      const time = document.createElement("time");
      time.dateTime = entry.created_at;
      time.textContent = entry.created_at;
      details.append(entry.visibility === "public" ? "Public" : "Private");
      if (entry.hidden) details.append(" · Hidden");
      if (entry.handled_at) details.append(" · Handled");
      details.append(" · ", time);
      const message = document.createElement("p");
      message.style.whiteSpace = "pre-wrap";
      message.style.overflowWrap = "anywhere";
      message.textContent = entry.message;
      article.append(heading, details, message);
      if (entry.visibility === "public") {
        article.append(entry.hidden
          ? makeAction(entry, "show", "Show publicly", false)
          : makeAction(entry, "hide", "Hide from public view", false));
      } else if (!entry.handled_at) {
        article.append(makeAction(entry, "handled", "Mark handled", true));
      }
      results.append(article);
    }
    if (!entries.length) {
      const empty = document.createElement("p");
      empty.textContent = "No guestbook records on this page.";
      results.append(empty);
    }
    const navigation = document.createElement("nav");
    navigation.setAttribute("aria-label", "Guestbook inbox pages");
    if (page > 1) {
      const newer = document.createElement("a");
      newer.href = `/guestbook-inbox?page=${page - 1}&desktop=1`;
      newer.textContent = "Newer";
      navigation.append(newer);
    }
    if (hasNext) {
      const older = document.createElement("a");
      older.href = `/guestbook-inbox?page=${page + 1}&desktop=1`;
      older.textContent = "Older";
      navigation.append(older);
    }
    results.append(navigation);
  }

  async function load() {
    try {
      const response = await fetch(`/api/guestbook-inbox?page=${page}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `Could not load Guestbook (${response.status}).`);
      render(data.entries, data.has_next);
      progress.textContent = `Loaded ${data.entries.length} Guestbook message(s).`;
      progress.dataset.state = "success";
    } catch (error) {
      progress.textContent = error.message || "Could not load Guestbook messages.";
      progress.dataset.state = "error";
    }
  }

  load();
})();
