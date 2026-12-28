(() => {
  const section = document.querySelector("#submission-stream");
  if (!section) return;

  const progress = document.querySelector("#submission-progress");
  const progressBar = document.querySelector("#submission-progress-bar");
  const diagnostics = document.querySelector("#submission-diagnostics");
  const output = document.querySelector("#submission-output");
  const results = document.querySelector("#submission-results");
  const page = Number(section.dataset.page || "1");
  const fields = [
    ["Message", "message"], ["Email", "email"], ["Phone", "phone"],
    ["Website", "website"], ["Instagram", "instagram"], ["TikTok", "tiktok"],
    ["YouTube", "youtube"], ["Facebook", "facebook"], ["X", "x"],
    ["Bluesky", "bluesky"], ["Substack", "substack"], ["Discord", "discord"],
    ["Discord invite code", "discord_invite"], ["Telegram", "telegram"],
    ["WhatsApp", "whatsapp"], ["Reddit", "reddit"], ["Signal", "signal"],
    ["Spotify", "spotify"], ["Other links", "other_links"],
  ];

  function setProgress(state, text) {
    progress.textContent = text;
    progress.dataset.state = state;
    if (state !== "busy") progressBar.hidden = true;
  }

  function appendOutput(line) {
    output.textContent += `${line}\n`;
    diagnostics.open = true;
  }

  function render(records, hasNext) {
    results.replaceChildren();
    if (!records.length) {
      const empty = document.createElement("p");
      empty.textContent = "No submissions on this page.";
      results.append(empty);
    }
    records.forEach((record) => {
      const article = document.createElement("article");
      article.className = "panel-card submission-record";
      const heading = document.createElement("h2");
      heading.textContent = record.fields.name || "Anonymous";
      article.append(heading);
      const dateLine = document.createElement("p");
      const time = document.createElement("time");
      time.dateTime = record.created_at;
      time.textContent = record.created_at;
      dateLine.append(time);
      if (record.handled_at) dateLine.append(" · Handled");
      article.append(dateLine);
      const list = document.createElement("dl");
      fields.forEach(([label, key]) => {
        if (!record.fields[key]) return;
        const term = document.createElement("dt");
        term.textContent = label;
        const detail = document.createElement("dd");
        detail.textContent = record.fields[key];
        list.append(term, detail);
      });
      article.append(list);
      if (!record.handled_at) {
        const form = document.createElement("form");
        form.action = "/submissions/handled";
        form.method = "post";
        const token = document.createElement("input");
        token.type = "hidden";
        token.name = "csrf_token";
        token.value = document.querySelector('input[name="csrf_token"]')?.value || "";
        const id = document.createElement("input");
        id.type = "hidden";
        id.name = "id";
        id.value = record.id;
        const desktop = document.createElement("input");
        desktop.type = "hidden";
        desktop.name = "desktop";
        desktop.value = "1";
        const label = document.createElement("label");
        const confirm = document.createElement("input");
        confirm.type = "checkbox";
        confirm.name = "confirm";
        confirm.value = "yes";
        confirm.required = true;
        label.append(confirm, " I understand this submission may be deleted 30 days after I mark it handled.");
        const button = document.createElement("button");
        button.type = "submit";
        button.textContent = "Mark handled";
        form.append(token, id, desktop, label, button);
        article.append(form);
      }
      results.append(article);
    });

    const navigation = document.createElement("nav");
    navigation.className = "submission-pagination";
    navigation.setAttribute("aria-label", "Submission pages");
    if (page > 1) {
      const newer = document.createElement("a");
      newer.href = `/submissions?page=${page - 1}&desktop=1`;
      newer.textContent = "Newer";
      navigation.append(newer);
    }
    if (hasNext) {
      const older = document.createElement("a");
      older.href = `/submissions?page=${page + 1}&desktop=1`;
      older.textContent = "Older";
      navigation.append(older);
    }
    results.append(navigation);
  }

  async function load() {
    setProgress("busy", "Starting Wrangler…");
    try {
      const response = await fetch(`/api/submissions/stream?page=${page}`, {
        headers: { Accept: "text/event-stream" },
      });
      if (!response.ok || !response.body) {
        throw new Error(`Unable to start Wrangler request (HTTP ${response.status}).`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finished = false;
      while (!finished) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const eventName = block.match(/^event: (.+)$/m)?.[1] || "message";
          const dataText = block.split("\n").filter((line) => line.startsWith("data: "))
            .map((line) => line.slice(6)).join("\n");
          if (dataText) {
            const data = JSON.parse(dataText);
            if (eventName === "status") setProgress("busy", data.text);
            if (eventName === "output") appendOutput(data.text);
            if (eventName === "complete") {
              render(data.records, data.has_next);
              setProgress("success", `Loaded ${data.records.length} submission(s).`);
              finished = true;
            }
            if (eventName === "error") {
              setProgress("error", data.error || "Wrangler could not read submissions.");
              diagnostics.open = true;
              finished = true;
            }
          }
          boundary = buffer.indexOf("\n\n");
        }
        if (done) finished = true;
      }
      if (progress.dataset.state === "busy") {
        setProgress("error", "Wrangler ended before Folio received a result.");
      }
    } catch (error) {
      setProgress("error", error.message || "Unable to read submissions.");
    }
  }

  load();
})();
