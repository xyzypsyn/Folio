(() => {
  const section = document.querySelector("#contact-inbox-stream");
  if (!section) return;
  const progress = document.querySelector("#contact-inbox-progress");
  const results = document.querySelector("#contact-inbox-records");
  const csrfToken = document.querySelector('input[name="csrf_token"]')?.value || "";
  const page = Number(section.dataset.page || "1");

  function makeHandledForm(entry) {
    const form = document.createElement("form");
    form.action = "/contact-inbox/handled";
    form.method = "post";
    for (const [name, value] of Object.entries({ csrf_token: csrfToken, desktop: "1", id: entry.id })) {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      input.value = value;
      form.append(input);
    }
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.name = "confirm";
    checkbox.value = "yes";
    checkbox.required = true;
    label.append(checkbox, " I understand this message may be deleted 30 days after I mark it handled.");
    const button = document.createElement("button");
    button.type = "submit";
    button.textContent = "Mark handled";
    form.append(label, button);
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
      const email = document.createElement("a");
      email.href = `mailto:${entry.email}`;
      email.textContent = entry.email;
      const time = document.createElement("time");
      time.dateTime = entry.created_at;
      time.textContent = entry.created_at;
      details.append(email, entry.handled_at ? " · Handled · " : " · ", time);
      const message = document.createElement("p");
      message.style.whiteSpace = "pre-wrap";
      message.style.overflowWrap = "anywhere";
      message.textContent = entry.message;
      article.append(heading, details, message);
      if (!entry.handled_at) article.append(makeHandledForm(entry));
      results.append(article);
    }
    if (!entries.length) {
      const empty = document.createElement("p");
      empty.textContent = "No Contact messages on this page.";
      results.append(empty);
    }
    const navigation = document.createElement("nav");
    navigation.setAttribute("aria-label", "Contact inbox pages");
    if (page > 1) {
      const newer = document.createElement("a");
      newer.href = `/contact-inbox?page=${page - 1}&desktop=1`;
      newer.textContent = "Newer";
      navigation.append(newer);
    }
    if (hasNext) {
      const older = document.createElement("a");
      older.href = `/contact-inbox?page=${page + 1}&desktop=1`;
      older.textContent = "Older";
      navigation.append(older);
    }
    results.append(navigation);
  }

  async function load() {
    try {
      const response = await fetch(`/api/contact-inbox?page=${page}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `Could not load Contact (${response.status}).`);
      render(data.entries, data.has_next);
      progress.textContent = `Loaded ${data.entries.length} Contact message(s).`;
      progress.dataset.state = "success";
    } catch (error) {
      progress.textContent = error.message || "Could not load Contact messages.";
      progress.dataset.state = "error";
    }
  }
  load();
})();
