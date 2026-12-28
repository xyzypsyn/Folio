(() => {
  const form = document.querySelector("#guestbook-form");
  if (!form) return;
  const entries = document.querySelector("#guestbook-entries");
  const status = document.querySelector("#guestbook-status");
  const loadStatus = document.querySelector("#guestbook-load-status");
  const more = document.querySelector("#guestbook-more");
  let page = 1;

  async function load(reset = false) {
    if (reset) { page = 1; entries.replaceChildren(); }
    loadStatus.textContent = "Loading…";
    more.disabled = true;
    try {
      const response = await fetch(`./api/guestbook?page=${page}`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not load messages.");
      if (reset && !result.entries.length) loadStatus.textContent = "No public messages yet.";
      else loadStatus.textContent = "";
      result.entries.forEach((entry) => {
        const article = document.createElement("article");
        article.className = "guestbook-entry";
        const heading = document.createElement("h3");
        heading.textContent = entry.name;
        const time = document.createElement("time");
        time.dateTime = entry.created_at;
        time.textContent = new Date(entry.created_at).toLocaleString();
        article.append(heading, time);
        if (entry.message) {
          const message = document.createElement("p");
          message.textContent = entry.message;
          article.append(message);
        }
        entries.append(article);
      });
      more.hidden = !result.has_next;
      if (result.has_next) page += 1;
    } catch (error) {
      loadStatus.textContent = error.message || "Could not load messages.";
    } finally {
      more.disabled = false;
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    status.textContent = "Sending…";
    try {
      const response = await fetch(form.action, { method: "POST", body: new FormData(form) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not send your message.");
      status.textContent = "Your Guestbook entry is public now.";
      form.reset();
      load(true);
    } catch (error) {
      status.textContent = error.message || "Could not send your message.";
    } finally {
      button.disabled = false;
    }
  });
  more.addEventListener("click", () => load());
  load(true);
})();
