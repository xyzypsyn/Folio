(() => {
  const MAX_FILE_BYTES = 26_214_400;
  const MAX_IMAGE_IMPORT_BYTES = 150 * 1024 * 1024;
  const form = document.querySelector("#post-form");
  const itemList = document.querySelector("#items");
  const statusMessage = document.querySelector("#status-message");
  const postTitle = document.querySelector("#post-title");
  const postSlug = document.querySelector("#post-slug");
  const postTime = document.querySelector("#post-time");
  const postStatus = document.querySelector("#post-status");
  const statusHelp = document.querySelector("#status-help");
  const saveButtons = Array.from(form.querySelectorAll("[data-save-post]"));
  const saveButton = document.querySelector("#save-button") || saveButtons[0];
  const streamStatusActions = Array.from(form.querySelectorAll("[data-status-action]"));
  const streamDiscardActions = Array.from(form.querySelectorAll("[data-discard-post]"));
  const streamDeleteActions = Array.from(form.querySelectorAll("[data-delete-post]"));
  const saveProgress = document.querySelector("#save-progress");
  const saveProgressBar = document.querySelector("#save-progress-bar");
  const saveProgressLabel = document.querySelector("#save-progress-label");
  const outputSummaryEl = document.querySelector("#output-status-summary");
  const previewFrame = document.querySelector("#preview-frame");
  const previewMessage = document.querySelector("#preview-message");
  const openPreviewLink = document.querySelector("#open-preview");
  const draftModeButton = document.querySelector("#preview-mode-draft");
  const publishedModeButton = document.querySelector("#preview-mode-published");
  const refreshPreviewButton = document.querySelector("#refresh-preview-button");
  const darkModeToggle = document.querySelector("#blog-dark-mode");
  const themeStatus = document.querySelector("#theme-status");
  const desktopMode = document.body.classList.contains("desktop-workspace");

  const outputDisplay = form.dataset.outputDisplay || "build";
  const suggestFilenameLabels = form.dataset.suggestFilenameLabels !== "false";
  const useImageFilenameAsAlt = form.dataset.useImageFilenameAsAlt === "true";
  const dngUploadSupported = form.dataset.dngSupported === "true";
  let slugWasEdited = false;
  let isDirty = false;
  let isSaving = false;
  let changeVersion = 0;
  let nextItemId = 0;
  let activePreviewMode = "draft";

  const itemLabels = {
    text: "Text",
    html: "HTML code",
    gallery: "Image gallery",
    audio: "Audio",
    document: "Document",
    youtube: "YouTube video",
  };
  const accepts = {
    gallery: `.jpg,.jpeg,.png,.webp,.gif,.bmp,.tif,.tiff,.heic,.heif,.avif,.mpo${dngUploadSupported ? ",.dng" : ""}`,
    audio: ".mp3,audio/mpeg",
    document: ".txt,.md,.markdown,.pdf,.html,.htm,.epub,.mobi,.azw,.azw3,.doc,.docx,.docm,.dot,.dotx,.odt,.ott,.rtf,.ppt,.pptx,.pptm,.odp,.key,.xls,.xlsx,.xlsm,.ods,.numbers,.pages,.csv",
  };

  function setBanner(element, state, text) {
    if (!element) return;
    element.textContent = text;
    if (state) {
      element.dataset.state = state;
    } else {
      delete element.dataset.state;
    }
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function documentAction(filename) {
    const extension = filename.slice(filename.lastIndexOf(".") + 1).toLowerCase();
    if (extension === "pdf") return { label: "Open PDF", download: false };
    if (extension === "txt") return { label: "Open TXT", download: false };
    if (["md", "markdown"].includes(extension)) return { label: "Open MD", download: false };
    if (["html", "htm"].includes(extension)) return { label: "Open HTML", download: false };
    return { label: `Download ${extension.toUpperCase()}`, download: true };
  }

  function markDirty() {
    changeVersion += 1;
    isDirty = true;
    notifyStreamParent();
  }

  function notifyStreamParent(saved = false) {
    if (form.dataset.streamItem !== "true" || window.parent === window) return;
    let timestamp = "";
    try {
      timestamp = postTime.value ? timestampFromLocal(postTime.value) : "";
    } catch {
      timestamp = "";
    }
    window.parent.postMessage({
      source: "folio-stream-editor",
      slug: form.dataset.editSlug || "",
      title: postTitle.value.trim() || (form.dataset.editSlug ? `Untitled — ${form.dataset.editSlug}` : "New post"),
      timestamp,
      status: postStatus.value,
      summary: form.elements.summary?.value || "",
      dirty: isDirty,
      saved,
      height: Math.ceil(form.offsetTop + form.offsetHeight + 24),
    }, location.origin);
  }

  function updateStatusControls() {
    const isEditing = Boolean(form.dataset.editSlug);
    const isPublished = postStatus.value === "published";
    if (statusHelp) {
      statusHelp.textContent = isPublished
        ? `This post is marked Published and will be included the next time you build ${outputDisplay}/. Nothing is deployed.`
        : `Drafts appear in local preview only and are excluded from ${outputDisplay}/index.html.`;
    }
    let saveLabel;
    if (form.dataset.streamItem === "true") {
      saveLabel = isPublished
        ? (isEditing ? "Save post" : "Publish post")
        : "Save draft";
    } else if (isEditing) {
      saveLabel = "Save changes";
    } else {
      saveLabel = isPublished ? "Publish post" : "Save draft";
    }
    saveButtons.forEach((button) => { button.textContent = saveLabel; });
    streamStatusActions.forEach((button) => {
      button.textContent = isPublished
        ? (isEditing ? "Revert to draft" : "Save as draft")
        : "Publish post";
    });
  }

  function updateOutputSummary(summary) {
    if (!outputSummaryEl || !summary) return;
    const display = summary.output_display || outputDisplay;
    const published = summary.published;
    const drafts = summary.drafts;
    const fileCount = summary.output_file_count;
    const indexExists = summary.index_exists !== false;
    outputSummaryEl.dataset.indexExists = String(indexExists);

    if (
      typeof published === "number" &&
      typeof drafts === "number" &&
      typeof fileCount === "number"
    ) {
      outputSummaryEl.textContent = indexExists && !summary.output_stale
        ? `${display}/index.html up to date — ${published} published post(s), ${drafts} draft(s), ${fileCount} output file(s).`
        : indexExists
          ? `${display}/index.html needs a build — ${published} published post(s), ${drafts} draft(s), ${fileCount} output file(s).`
        : `${display}/index.html has not been built yet (${published} published post(s), ${drafts} draft(s)).`;
    }
  }

  function setPreviewMode(mode, refresh = true) {
    activePreviewMode = mode === "published" ? "published" : "draft";
    const isPublished = activePreviewMode === "published";
    if (draftModeButton) {
      draftModeButton.setAttribute("aria-pressed", String(!isPublished));
    }
    if (publishedModeButton) {
      publishedModeButton.setAttribute("aria-pressed", String(isPublished));
    }
    const baseUrl = isPublished ? "/published-preview/" : "/preview/";
    const targetUrl = refresh ? `${baseUrl}?refresh=${Date.now()}` : baseUrl;
    if (openPreviewLink) openPreviewLink.href = targetUrl;
    if (previewFrame) previewFrame.src = targetUrl;
    if (previewMessage) {
      const hasPublishedOutput = outputSummaryEl?.dataset.indexExists !== "false";
      previewMessage.textContent = isPublished
        ? hasPublishedOutput
          ? `Previewing the last built ${outputDisplay}/index.html — build again to include recent post changes.`
          : `No published output exists at ${outputDisplay}/index.html. Build the published site first.`
        : `Previewing drafts and published posts. Build the published output separately when it is ready.`;
    }
  }

  if (desktopMode && openPreviewLink) {
    openPreviewLink.addEventListener("click", (event) => {
      if (activePreviewMode === "published") {
        setPreviewMode("published", true);
      } else {
        buildAndOpenSite(event.currentTarget, true, false);
      }
      document.querySelector("#preview-section")?.scrollIntoView({
        behavior: "smooth",
        block: "start",
      });
    });
  }

  function localDateTimeValue(value = new Date()) {
    const local = new Date(value.getTime() - value.getTimezoneOffset() * 60_000);
    return local.toISOString().slice(0, 19);
  }

  function timestampFromLocal(value) {
    return new Date(value).toISOString().replace(/\.\d{3}Z$/, "Z");
  }

  function updateUtcDisplay() {
    const output = document.querySelector("#utc-time");
    if (!postTime.value) {
      output.textContent = "";
      return;
    }
    const timestamp = timestampFromLocal(postTime.value);
    output.textContent = `Stored as ${timestamp} (UTC).`;
  }

  function slugify(value) {
    return value
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
  }

  function updateGeneratedSlug() {
    if (slugWasEdited || form.dataset.editSlug) return;
    const fromTitle = slugify(postTitle.value);
    if (postTime.value) {
      const suffix = timestampFromLocal(postTime.value)
        .slice(0, 19)
        .replace(/[T:]/g, "-");
      postSlug.value = `${fromTitle || "entry"}-${suffix}`;
    }
  }

  function makeButton(text, label, action, className = "") {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = text;
    if (className) button.className = className;
    button.setAttribute("aria-label", label);
    button.addEventListener("click", action);
    return button;
  }

  function makeTextControl(parent, labelText, id, type = "text") {
    const wrapper = document.createElement("div");
    wrapper.className = "field-group";
    const label = document.createElement("label");
    label.htmlFor = id;
    label.textContent = labelText;
    const input = document.createElement("input");
    input.id = id;
    input.type = type;
    wrapper.append(label, input);
    parent.append(wrapper);
    return input;
  }

  function cleanClipboardHTML(source) {
    const allowed = new Set([
      "A", "B", "BLOCKQUOTE", "BR", "CODE", "DD", "DL", "DT", "DIV",
      "EM", "FIGCAPTION", "FIGURE", "H1", "H2", "H3", "H4", "H5", "H6",
      "I", "LI", "MAIN", "NAV", "OL", "P", "PRE", "SECTION", "SPAN",
      "STRONG", "TABLE", "TBODY", "TD", "TH", "THEAD", "TR", "U", "UL",
    ]);
    const parsed = new DOMParser().parseFromString(source, "text/html");

    function copyNode(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        return document.createTextNode(node.nodeValue || "");
      }
      if (!(node instanceof Element)) return document.createDocumentFragment();
      const tag = node.tagName.toUpperCase();
      if (["SCRIPT", "STYLE", "IFRAME", "OBJECT", "EMBED"].includes(tag)) {
        return document.createDocumentFragment();
      }
      const container = allowed.has(tag)
        ? document.createElement(tag.toLowerCase())
        : document.createDocumentFragment();
      if (tag === "A" && container instanceof HTMLAnchorElement) {
        const href = node.getAttribute("href") || "";
        let safe = false;
        try {
          const parsedUrl = new URL(href, window.location.href);
          safe =
            ["http:", "https:", "mailto:", "tel:"].includes(parsedUrl.protocol) &&
            !href.trim().startsWith("//") &&
            !href.trim().startsWith("\\");
        } catch {
          safe = false;
        }
        if (safe) container.setAttribute("href", href);
      }
      for (const child of node.childNodes) container.append(copyNode(child));
      return container;
    }

    const fragment = document.createDocumentFragment();
    for (const child of parsed.body.childNodes) fragment.append(copyNode(child));
    return fragment;
  }

  function escapeHTML(value) {
    return value
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function plainTextWithCodeBlocks(plain) {
    const pattern = /\[code(?:=[^\]]*)?\]([\s\S]*?)\[\/code\]/gi;
    let cursor = 0;
    let html = "";
    for (const match of plain.matchAll(pattern)) {
      const before = plain.slice(cursor, match.index);
      html += escapeHTML(before).replace(/\r\n?|\n/g, "<br>");
      html += `<pre><code>${escapeHTML(match[1])}</code></pre>`;
      cursor = match.index + match[0].length;
    }
    html += escapeHTML(plain.slice(cursor)).replace(/\r\n?|\n/g, "<br>");
    return html;
  }

  function insertAtSelection(editor, fragment) {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount === 0) return;
    const range = selection.getRangeAt(0);
    if (!editor.contains(range.commonAncestorContainer)) return;
    range.deleteContents();
    const endMarker = document.createTextNode("");
    fragment.append(endMarker);
    range.insertNode(fragment);
    range.setStartAfter(endMarker);
    range.collapse(true);
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function safeUrlOrNull(raw) {
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith("//") || trimmed.startsWith("\\")) return null;
    try {
      const parsed = new URL(trimmed, window.location.href);
      if (["http:", "https:", "mailto:", "tel:"].includes(parsed.protocol)) {
        return trimmed;
      }
    } catch {
      return null;
    }
    return null;
  }

  function addRichTextEditor(parent, id) {
    const toolbar = document.createElement("div");
    toolbar.className = "editor-toolbar";
    toolbar.setAttribute("role", "group");
    toolbar.setAttribute("aria-label", "Text formatting");

    const editor = document.createElement("div");
    editor.id = `editor-${id}`;
    editor.className = "rich-editor";
    editor.contentEditable = "true";
    editor.setAttribute("role", "textbox");
    editor.setAttribute("aria-multiline", "true");
    editor.setAttribute("aria-label", "Text content; type or paste formatted text");

    const formatButtons = [];
    for (const [command, label] of [
      ["bold", "Bold"],
      ["italic", "Italic"],
      ["underline", "Underline"],
      ["formatBlock", "Code block"],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.setAttribute("aria-pressed", "false");
      button.dataset.command = command;
      button.addEventListener("mousedown", (event) => event.preventDefault());
      button.addEventListener("click", () => {
        editor.focus();
        if (command === "formatBlock") {
          const isPre =
            document.queryCommandValue("formatBlock").toLowerCase() === "pre";
          document.execCommand("formatBlock", false, isPre ? "p" : "pre");
        } else {
          document.execCommand(command, false, undefined);
        }
        syncToolbarState();
        markDirty();
      });
      toolbar.append(button);
      formatButtons.push(button);
    }

    const linkBar = document.createElement("div");
    linkBar.className = "link-popover";
    linkBar.hidden = true;
    const linkInput = document.createElement("input");
    linkInput.type = "url";
    linkInput.placeholder = "https://example.com";
    linkInput.setAttribute("aria-label", "Link URL");
    const linkApply = makeButton("Apply link", "Apply link URL", () => {
      const safe = safeUrlOrNull(linkInput.value);
      if (!safe) {
        linkInput.setCustomValidity("Enter a valid http://, https://, mailto:, or tel: URL.");
        linkInput.reportValidity();
        return;
      }
      linkInput.setCustomValidity("");
      editor.focus();
      const selection = window.getSelection();
      if (savedRange && selection) {
        selection.removeAllRanges();
        selection.addRange(savedRange);
      }
      if (selection && selection.rangeCount > 0 && !selection.isCollapsed) {
        document.execCommand("createLink", false, safe);
      } else {
        const anchor = document.createElement("a");
        anchor.href = safe;
        anchor.textContent = safe;
        const fragment = document.createDocumentFragment();
        fragment.append(anchor);
        insertAtSelection(editor, fragment);
      }
      linkBar.hidden = true;
      linkInput.value = "";
      savedRange = null;
      markDirty();
    });
    const linkCancel = makeButton("Cancel", "Cancel link insertion", () => {
      linkBar.hidden = true;
      linkInput.value = "";
      savedRange = null;
      editor.focus();
    });
    linkBar.append(linkInput, linkApply, linkCancel);

    let savedRange = null;
    const linkButton = document.createElement("button");
    linkButton.type = "button";
    linkButton.textContent = "Link";
    linkButton.addEventListener("mousedown", (event) => event.preventDefault());
    linkButton.addEventListener("click", () => {
      const selection = window.getSelection();
      if (
        selection &&
        selection.rangeCount > 0 &&
        editor.contains(selection.getRangeAt(0).commonAncestorContainer)
      ) {
        savedRange = selection.getRangeAt(0).cloneRange();
      } else {
        savedRange = null;
      }
      linkBar.hidden = !linkBar.hidden;
      if (!linkBar.hidden) {
        linkInput.focus();
      }
    });
    toolbar.append(linkButton);

    function syncToolbarState() {
      const selection = window.getSelection();
      const inEditor =
        selection &&
        selection.rangeCount > 0 &&
        editor.contains(selection.anchorNode);
      if (!inEditor) return;
      for (const button of formatButtons) {
        const cmd = button.dataset.command;
        const active =
          cmd === "formatBlock"
            ? document.queryCommandValue("formatBlock").toLowerCase() === "pre"
            : document.queryCommandState(cmd);
        button.setAttribute("aria-pressed", String(Boolean(active)));
      }
    }

    editor.addEventListener("keyup", syncToolbarState);
    editor.addEventListener("mouseup", syncToolbarState);
    editor.addEventListener("input", markDirty);

    editor.addEventListener("paste", (event) => {
      const clipboard = event.clipboardData;
      if (!clipboard) return;
      event.preventDefault();
      const html = clipboard.getData("text/html");
      if (html) {
        insertAtSelection(editor, cleanClipboardHTML(html));
      } else {
        const plain = clipboard.getData("text/plain");
        const codePattern = /\[code(?:=[^\]]*)?\]([\s\S]*?)\[\/code\]/gi;
        if (codePattern.test(plain)) {
          insertAtSelection(
            editor,
            cleanClipboardHTML(plainTextWithCodeBlocks(plain)),
          );
        } else {
          document.execCommand("insertText", false, plain);
        }
      }
      markDirty();
    });

    parent.append(toolbar, linkBar, editor);
    return editor;
  }

  function escapeMarkdownText(value) {
    return value.replace(/([\\`*_{}\[\]()#+.!|>~-])/g, "\\$1");
  }

  function clipboardHtmlToMarkdown(source) {
    const root = document.createElement("div");
    root.append(cleanClipboardHTML(source));

    const plainInline = (node) => {
      if (node.nodeType === Node.TEXT_NODE) return escapeMarkdownText(node.nodeValue || "");
      if (!(node instanceof Element)) return Array.from(node.childNodes || []).map(plainInline).join("");
      const children = Array.from(node.childNodes).map(plainInline).join("");
      if (node.tagName === "BR") return "  \n";
      if (node.tagName === "STRONG" || node.tagName === "B") return `**${children}**`;
      if (node.tagName === "EM" || node.tagName === "I") return `*${children}*`;
      if (node.tagName === "CODE") return `\`${children.replaceAll("`", "\\`")}\``;
      if (node.tagName === "A") {
        const href = safeUrlOrNull(node.getAttribute("href") || "");
        return href ? `[${children}](${href.replace(/[()]/g, "\\$&")})` : children;
      }
      return children;
    };

    const blocks = (node, depth = 0) => {
      if (node.nodeType === Node.TEXT_NODE) {
        const text = (node.nodeValue || "").trim();
        return text ? escapeMarkdownText(text) : "";
      }
      if (!(node instanceof Element)) {
        return Array.from(node.childNodes || []).map((child) => blocks(child, depth)).filter(Boolean).join("\n\n");
      }
      const tag = node.tagName;
      if (tag === "BR") return "\n";
      if (/^H[1-6]$/.test(tag)) {
        return `${"#".repeat(Number(tag[1]))} ${Array.from(node.childNodes).map(plainInline).join("").trim()}`;
      }
      if (tag === "PRE") {
        const code = node.textContent.replace(/^\n+|\n+$/g, "");
        return `\`\`\`\n${code}\n\`\`\``;
      }
      if (tag === "BLOCKQUOTE") {
        return Array.from(node.childNodes).map((child) => blocks(child, depth)).join("\n\n")
          .split("\n").map((line) => `> ${line}`).join("\n");
      }
      if (tag === "UL" || tag === "OL") {
        let index = 0;
        return Array.from(node.children).filter((child) => child.tagName === "LI").map((item) => {
          index += 1;
          const marker = tag === "OL" ? `${index}.` : "-";
          const inline = Array.from(item.childNodes)
            .filter((child) => !(child instanceof Element && ["UL", "OL"].includes(child.tagName)))
            .map(plainInline).join("").trim();
          const nested = Array.from(item.children)
            .filter((child) => child.tagName === "UL" || child.tagName === "OL")
            .map((child) => blocks(child, depth + 1));
          return `${"  ".repeat(depth)}${marker} ${inline}${nested.length ? `\n${nested.join("\n")}` : ""}`;
        }).join("\n");
      }
      if (tag === "TABLE") {
        const rows = Array.from(node.querySelectorAll("tr"));
        if (!rows.length) return "";
        const cells = rows.map((row) => Array.from(row.children)
          .filter((cell) => cell.tagName === "TH" || cell.tagName === "TD")
          .map((cell) => Array.from(cell.childNodes).map(plainInline).join("").replaceAll("|", "\\|").trim()));
        const columns = Math.max(...cells.map((row) => row.length));
        const renderRow = (row) => `| ${Array.from({ length: columns }, (_, i) => row[i] || "").join(" | ")} |`;
        return [renderRow(cells[0]), renderRow(Array(columns).fill("---")), ...cells.slice(1).map(renderRow)].join("\n");
      }
      if (["P", "DT", "DD"].includes(tag)) {
        return Array.from(node.childNodes).map(plainInline).join("").trim();
      }
      if (["DIV", "SECTION", "FIGURE", "DL"].includes(tag)) {
        const children = Array.from(node.childNodes);
        const hasBlockChildren = children.some((child) => child instanceof Element &&
          ["P", "DIV", "SECTION", "H1", "H2", "H3", "H4", "H5", "H6", "UL", "OL", "BLOCKQUOTE", "PRE", "TABLE"].includes(child.tagName));
        if (!hasBlockChildren) return plainInline(node).trim();
        return children.map((child) => blocks(child, depth)).filter(Boolean).join("\n\n");
      }
      return plainInline(node);
    };

    return Array.from(root.childNodes).map((node) => blocks(node)).filter(Boolean).join("\n\n").trim();
  }

  function addTextEditor(parent, id, initialItem) {
    if (initialItem?.editor_format === "html") return addRichTextEditor(parent, id);

    const container = document.createElement("div");
    container.className = "markdown-editor";
    const toolbar = document.createElement("div");
    toolbar.className = "editor-toolbar markdown-toolbar";
    toolbar.setAttribute("role", "group");
    toolbar.setAttribute("aria-label", "Markdown formatting");
    const modes = document.createElement("div");
    modes.className = "markdown-mode-switch";
    modes.setAttribute("role", "group");
    modes.setAttribute("aria-label", "Text editor view");

    const source = document.createElement("textarea");
    source.dataset.role = "markdown-source";
    source.setAttribute("aria-label", "Text content in Markdown");
    source.rows = 10;
    source.spellcheck = true;
    source.value = initialItem?.text || "";
    source.placeholder = "Write in Markdown. Paste rich text to convert headings, lists, links, emphasis, and tables.";

    const preview = document.createElement("div");
    preview.className = "markdown-live-preview text-content";
    preview.hidden = true;
    preview.setAttribute("aria-label", "Rendered text preview");
    preview.setAttribute("aria-live", "polite");
    const previewStatus = document.createElement("p");
    previewStatus.className = "hint markdown-preview-status";
    previewStatus.setAttribute("role", "status");
    previewStatus.hidden = true;

    let previewRequest = 0;
    let previewTimer = null;
    const renderPreview = async () => {
      const requestId = ++previewRequest;
      previewStatus.textContent = "Rendering preview…";
      const data = new FormData();
      data.append("csrf_token", form.elements.csrf_token.value);
      data.append("text", source.value);
      try {
        const response = await fetch("/api/markdown-preview", { method: "POST", body: data });
        const result = await response.json();
        if (requestId !== previewRequest) return;
        if (!response.ok) throw new Error(result.error || "Unable to render preview.");
        preview.innerHTML = result.html;
        previewStatus.textContent = "Preview uses the generated site’s Markdown renderer.";
      } catch (error) {
        if (requestId !== previewRequest) return;
        previewStatus.textContent = error.message || "Unable to render preview.";
      }
    };
    const updatePreviewSoon = () => {
      if (preview.hidden) return;
      clearTimeout(previewTimer);
      previewTimer = setTimeout(renderPreview, 250);
    };

    const setMode = (mode) => {
      const showingPreview = mode === "preview";
      source.hidden = showingPreview;
      toolbar.hidden = showingPreview;
      preview.hidden = !showingPreview;
      previewStatus.hidden = !showingPreview;
      writeButton.setAttribute("aria-pressed", String(!showingPreview));
      previewButton.setAttribute("aria-pressed", String(showingPreview));
      if (showingPreview) renderPreview();
      else source.focus();
    };

    const writeButton = document.createElement("button");
    writeButton.type = "button";
    writeButton.textContent = "Write";
    writeButton.setAttribute("aria-pressed", "true");
    const previewButton = document.createElement("button");
    previewButton.type = "button";
    previewButton.textContent = "Preview";
    previewButton.setAttribute("aria-pressed", "false");
    writeButton.addEventListener("click", () => setMode("write"));
    previewButton.addEventListener("click", () => setMode("preview"));
    modes.append(writeButton, previewButton);

    const applyInline = (before, after = before, fallback = "text") => {
      const start = source.selectionStart;
      const end = source.selectionEnd;
      const selected = source.value.slice(start, end) || fallback;
      source.setRangeText(`${before}${selected}${after}`, start, end, "select");
      source.setSelectionRange(start + before.length, start + before.length + selected.length);
      source.focus();
      source.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const applyLinePrefix = (prefix) => {
      const start = source.selectionStart;
      const lineStart = source.value.lastIndexOf("\n", Math.max(0, start - 1)) + 1;
      source.setRangeText(prefix, lineStart, lineStart, "end");
      source.focus();
      source.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const applyLink = () => {
      const start = source.selectionStart;
      const end = source.selectionEnd;
      const selected = source.value.slice(start, end) || "link text";
      const url = "https://example.com";
      const insertion = `[${selected}](${url})`;
      source.setRangeText(insertion, start, end, "end");
      const urlStart = start + selected.length + 3;
      source.setSelectionRange(urlStart, urlStart + url.length);
      source.focus();
      source.dispatchEvent(new Event("input", { bubbles: true }));
    };
    for (const [label, action] of [
      ["Bold", () => applyInline("**")],
      ["Italic", () => applyInline("*")],
      ["Link", applyLink],
      ["Heading", () => applyLinePrefix("## ")],
      ["Bulleted list", () => applyLinePrefix("- ")],
      ["Quote", () => applyLinePrefix("> ")],
      ["Code block", () => applyInline("```\n", "\n```", "code")],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.setAttribute("aria-label", `${label} in Markdown`);
      button.addEventListener("mousedown", (event) => event.preventDefault());
      button.addEventListener("click", action);
      toolbar.append(button);
    }

    source.addEventListener("input", () => {
      markDirty();
      updatePreviewSoon();
    });
    source.addEventListener("paste", (event) => {
      const html = event.clipboardData?.getData("text/html");
      if (!html) return;
      const converted = clipboardHtmlToMarkdown(html);
      if (!converted) return;
      event.preventDefault();
      source.setRangeText(converted, source.selectionStart, source.selectionEnd, "end");
      source.dispatchEvent(new Event("input", { bubbles: true }));
    });

    container.append(modes, toolbar, source, preview, previewStatus);
    parent.append(container);
    return source;
  }

  function revokePreviewUrls(container) {
    container.querySelectorAll("[data-object-url]").forEach((element) => {
      URL.revokeObjectURL(element.dataset.objectUrl);
    });
  }

  function refreshSelectedFiles(block, fileInput, selectedList, onRemove) {
    revokePreviewUrls(selectedList);
    selectedList.replaceChildren();
    Array.from(fileInput.files || []).forEach((file, index) => {
      const row = document.createElement("li");
      row.className = "selected-file-row";

      if (block.dataset.kind === "gallery") {
        const thumb = document.createElement("img");
        thumb.className = "file-thumb";
        const objectUrl = URL.createObjectURL(file);
        thumb.src = objectUrl;
        thumb.dataset.objectUrl = objectUrl;
        thumb.alt = "";
        row.append(thumb);
      }

      const meta = document.createElement("div");
      meta.className = "file-meta";
      const filename = document.createElement("span");
      filename.className = "file-name";
      const fileLimit = block.dataset.kind === "gallery"
        ? MAX_IMAGE_IMPORT_BYTES
        : MAX_FILE_BYTES;
      const oversized = file.size > fileLimit;
      filename.textContent = `${file.name} (${formatBytes(file.size)})`;
      meta.append(filename);
      if (oversized) {
        const warn = document.createElement("span");
        warn.className = "file-warning";
        warn.textContent = block.dataset.kind === "gallery"
          ? "Exceeds the 150 MiB image import limit."
          : "Exceeds 25 MiB Cloudflare Pages limit.";
        meta.append(warn);
      }

      if (block.dataset.kind === "gallery") {
        row.append(meta);
        row.append(
          makeButton("Remove image", `Remove ${file.name} from this upload`, () => {
            const files = Array.from(fileInput.files || []);
            files.splice(index, 1);
            const transfer = new DataTransfer();
            files.forEach((selectedFile) => transfer.items.add(selectedFile));
            fileInput.files = transfer.files;
            onRemove?.(files);
            refreshSelectedFiles(block, fileInput, selectedList, onRemove);
            markDirty();
          }),
        );
      } else if (block.dataset.kind === "audio") {
        const label = document.createElement("input");
        label.type = "text";
        label.className = "audio-file-label";
        label.value = block._audioLabels?.get(`${file.name}:${file.size}:${file.lastModified}`) || "";
        label.placeholder = suggestFilenameLabels ? file.name : "Optional audio label";
        label.setAttribute("aria-label", `Optional label for ${file.name}`);
        label.addEventListener("input", () => {
          block._audioLabels?.set(`${file.name}:${file.size}:${file.lastModified}`, label.value);
          markDirty();
        });
        row.append(meta, label);
        row.append(
          makeButton("Remove audio", `Remove ${file.name} from this post`, () => {
            const files = Array.from(fileInput.files || []);
            files.splice(index, 1);
            const transfer = new DataTransfer();
            files.forEach((selectedFile) => transfer.items.add(selectedFile));
            fileInput.files = transfer.files;
            onRemove?.(files);
            refreshSelectedFiles(block, fileInput, selectedList, onRemove);
            markDirty();
          }),
        );
      } else {
        row.append(meta);
        if (block.dataset.kind === "document") {
          const objectUrl = URL.createObjectURL(file);
          const action = documentAction(file.name);
          const open = document.createElement("a");
          open.className = "document-file-action";
          open.href = objectUrl;
          open.target = "_blank";
          open.rel = "noopener noreferrer";
          open.textContent = action.label;
          open.dataset.objectUrl = objectUrl;
          if (action.download) open.download = file.name;
          row.append(open);
        }
      }
      selectedList.append(row);
    });
  }

  function updateItemOrderUI() {
    const rows = Array.from(itemList.children);
    const total = rows.length;
    rows.forEach((row, index) => {
      const block = row.querySelector(".item-card");
      const kind = block.dataset.kind;
      const badge = block.querySelector(".item-badge");
      if (badge) {
        badge.textContent = `${index + 1} of ${total} · ${itemLabels[kind]}`;
      }
      const upButton = block.querySelector('[data-action="move-up"]');
      const downButton = block.querySelector('[data-action="move-down"]');
      if (upButton) upButton.disabled = index === 0;
      if (downButton) downButton.disabled = index === total - 1;
    });
  }

  function addItem(kind, initialItem = null, shouldFocus = true) {
    const id = nextItemId++;
    const row = document.createElement("li");
    row.className = "item-row";
    const block = document.createElement("fieldset");
    block.className = "item-card";
    block.dataset.kind = kind;

    const legend = document.createElement("legend");
    legend.className = "sr-only";
    legend.textContent = itemLabels[kind];
    block.append(legend);

    const cardHeader = document.createElement("div");
    cardHeader.className = "item-card-header";
    const badge = document.createElement("span");
    badge.className = "item-badge";
    badge.textContent = itemLabels[kind];

    const actions = document.createElement("div");
    actions.className = "item-actions";
    const moveUpBtn = makeButton("Move up", `Move ${itemLabels[kind]} item up`, () => {
      const previous = row.previousElementSibling;
      if (previous) {
        itemList.insertBefore(row, previous);
        updateItemOrderUI();
        markDirty();
      }
    });
    moveUpBtn.dataset.action = "move-up";
    const moveDownBtn = makeButton("Move down", `Move ${itemLabels[kind]} item down`, () => {
      const next = row.nextElementSibling;
      if (next) {
        itemList.insertBefore(next, row);
        updateItemOrderUI();
        markDirty();
      }
    });
    moveDownBtn.dataset.action = "move-down";
    const removeBtn = makeButton(
      "Remove",
      `Remove ${itemLabels[kind]} item`,
      () => {
        revokePreviewUrls(row);
        row.remove();
        updateItemOrderUI();
        markDirty();
      },
      "danger-ghost",
    );
    actions.append(moveUpBtn, moveDownBtn, removeBtn);
    cardHeader.append(badge, actions);
    block.append(cardHeader);

    const title = makeTextControl(block, "Item title (optional)", `item-title-${id}`);
    title.dataset.role = "item-title";
    title.placeholder = kind === "document" ? "Optional link title" : "Optional heading for this block";
    title.addEventListener("input", markDirty);
    if (initialItem) title.value = initialItem.title || "";
    if (kind === "document" && suggestFilenameLabels && initialItem?.file && !title.value) {
      title.placeholder = initialItem.file;
    }

    let primaryFocusTarget = title;

    if (kind === "document") {
      const description = makeTextControl(
        block,
        "Description (optional)",
        `item-description-${id}`,
      );
      description.dataset.role = "item-description";
      description.placeholder = "A short explanation shown under the link";
      description.addEventListener("input", markDirty);
      if (initialItem) description.value = initialItem.description || "";
    }

    if (kind === "text") {
      const editor = addTextEditor(block, id, initialItem);
      if (initialItem?.editor_format === "html") editor.innerHTML = initialItem.editor_html || "";
      primaryFocusTarget = editor;
    } else if (kind === "html") {
      const source = document.createElement("textarea");
      source.dataset.role = "html-source";
      source.setAttribute("aria-label", "HTML source code");
      source.rows = 12;
      source.spellcheck = false;
      source.value = initialItem?.html || "";
      source.addEventListener("input", markDirty);
      block.append(source);
      primaryFocusTarget = source;
    } else if (kind === "youtube") {
      const videoList = document.createElement("ol");
      videoList.className = "youtube-video-list";
      videoList.setAttribute("aria-label", "Videos in this YouTube item");
      const initialVideos = initialItem?.videos || (
        initialItem?.video_url
          ? [{ video_url: initialItem.video_url, title: initialItem.title || "" }]
          : []
      );
      let videoRowId = 0;

      const updateVideoRows = () => {
        const rows = Array.from(videoList.children);
        rows.forEach((row, index) => {
          row.querySelector(".youtube-video-heading").textContent = `Video ${index + 1}`;
          const remove = row.querySelector("[data-remove-youtube-video]");
          remove.disabled = rows.length === 1;
        });
      };

      const addVideoRow = (video = {}, shouldFocus = false) => {
        const rowId = ++videoRowId;
        const row = document.createElement("li");
        row.className = "youtube-video-row";
        const heading = document.createElement("span");
        heading.className = "youtube-video-heading";
        const videoTitle = document.createElement("input");
        videoTitle.type = "text";
        videoTitle.id = `item-youtube-${id}-title-${rowId}`;
        videoTitle.setAttribute("aria-label", `Video ${rowId} title (optional)`);
        videoTitle.placeholder = "Optional name for this video";
        videoTitle.className = "youtube-video-title";
        videoTitle.value = video.title || "";
        videoTitle.addEventListener("input", markDirty);
        const videoUrl = document.createElement("input");
        videoUrl.type = "text";
        videoUrl.id = `item-youtube-${id}-url-${rowId}`;
        videoUrl.setAttribute("aria-label", `Video ${rowId} YouTube URL or ID`);
        videoUrl.dataset.role = "youtube-url";
        videoUrl.placeholder = "Paste share link or 11-character video ID";
        videoUrl.value = video.video_url || "";
        videoUrl.addEventListener("input", markDirty);
        const remove = makeButton(
          "Remove video",
          "Remove this YouTube video from the item",
          () => {
            row.remove();
            updateVideoRows();
            markDirty();
          },
          "danger-ghost",
        );
        remove.dataset.removeYoutubeVideo = "true";
        row.append(heading, videoTitle, videoUrl, remove);
        videoList.append(row);
        updateVideoRows();
        if (shouldFocus) videoUrl.focus();
        return row;
      };

      (initialVideos.length ? initialVideos : [{}]).forEach((video) => addVideoRow(video));
      const addVideoButton = makeButton(
        "Add another video",
        "Add another YouTube video to this item",
        () => {
          addVideoRow({}, true);
          markDirty();
        },
      );
      addVideoButton.className = "youtube-add-video";
      block.append(videoList, addVideoButton);
      primaryFocusTarget = videoList.querySelector('[data-role="youtube-url"]');
    } else {
      const dropzone = document.createElement("div");
      dropzone.className = "file-dropzone";

      const fileInput = document.createElement("input");
      fileInput.id = `item-file-${id}`;
      fileInput.type = "file";
      fileInput.accept = accepts[kind];
      fileInput.multiple = kind === "gallery" || kind === "audio";
      fileInput.setAttribute("aria-label", `${itemLabels[kind]} files`);

      const dropHint = document.createElement("p");
      dropHint.className = "hint";
      dropHint.textContent =
        kind === "gallery"
          ? `Choose or drop images (JPEG, PNG, WebP, GIF, BMP, TIFF, HEIC/HEIF, AVIF, MPO${dngUploadSupported ? ", DNG" : ""}). Image imports up to 150 MiB; published output files must be 25 MiB or less.`
          : kind === "audio"
            ? "Choose or drop one or more MP3 audio files (max 25 MiB each). Each file becomes its own audio item with an optional label."
            : "Choose or drop Markdown, PDF, HTML, ebook, or office documents (max 25 MiB). Markdown displays in the post; EPUB and office files download.";
      dropzone.append(fileInput, dropHint);
      block.append(dropzone);

      const selected = document.createElement("ul");
      selected.className = "selected-files";
      selected.setAttribute("aria-label", "Selected files");

      let stagedFiles = [];
      const initialAudioTracks = kind === "audio"
        ? (initialItem?.media || (initialItem?.file ? [{ file: initialItem.file, title: initialItem.title || "" }] : []))
        : [];
      block._audioLabels = new Map();
      const rememberRemainingFiles = (files) => { stagedFiles = files; };
      const addSeparateAudioItems = (incoming) => {
        const previousFiles = [...stagedFiles];
        incoming.forEach((file) => {
          const nextBlock = addItem("audio", null, false);
          const nextInput = nextBlock.querySelector('input[type="file"]');
          const transfer = new DataTransfer();
          transfer.items.add(file);
          nextInput.files = transfer.files;
          nextInput.dispatchEvent(new Event("change", { bubbles: true }));
        });
        if (previousFiles.length) {
          const restore = new DataTransfer();
          previousFiles.forEach((file) => restore.items.add(file));
          fileInput.files = restore.files;
        } else {
          fileInput.value = "";
        }
        stagedFiles = previousFiles;
        refreshSelectedFiles(block, fileInput, selected, rememberRemainingFiles);
      };
      const mergeFiles = (incomingList) => {
        const incoming = Array.from(incomingList || []);
        if (!incoming.length) return;
        if (kind === "document" && suggestFilenameLabels && !title.value.trim()) {
          title.placeholder = incoming[0].name;
        }
        if (kind === "audio") {
          if (stagedFiles.length || initialAudioTracks.length) {
            addSeparateAudioItems(incoming);
            return;
          }
          const [first, ...additional] = incoming;
          if (!first) return;
          const transfer = new DataTransfer();
          transfer.items.add(first);
          fileInput.files = transfer.files;
          stagedFiles = [first];
          refreshSelectedFiles(block, fileInput, selected, rememberRemainingFiles);
          markDirty();
          if (additional.length) addSeparateAudioItems(additional);
          return;
        }
        if (kind === "gallery") {
          const transfer = new DataTransfer();
          const combined = [...stagedFiles, ...incoming];
          combined.forEach((f) => transfer.items.add(f));
          fileInput.files = transfer.files;
          stagedFiles = combined;
          refreshSelectedFiles(block, fileInput, selected, rememberRemainingFiles);
        } else {
          const transfer = new DataTransfer();
          transfer.items.add(incoming[0]);
          fileInput.files = transfer.files;
          stagedFiles = [incoming[0]];
          refreshSelectedFiles(block, fileInput, selected, rememberRemainingFiles);
        }
        markDirty();
      };

      fileInput.addEventListener("change", () => {
        if (kind === "audio") {
          mergeFiles(Array.from(fileInput.files || []));
        } else if (kind === "gallery" && stagedFiles.length) {
          const newlyPicked = Array.from(fileInput.files || []);
          mergeFiles(newlyPicked);
        } else {
          stagedFiles = Array.from(fileInput.files || []);
          if (kind === "document" && suggestFilenameLabels && stagedFiles[0] && !title.value.trim()) {
            title.placeholder = stagedFiles[0].name;
          }
          refreshSelectedFiles(block, fileInput, selected, rememberRemainingFiles);
          markDirty();
        }
      });

      dropzone.addEventListener("dragover", (event) => {
        event.preventDefault();
        dropzone.classList.add("is-dragover");
      });
      dropzone.addEventListener("dragleave", () => {
        dropzone.classList.remove("is-dragover");
      });
      dropzone.addEventListener("drop", (event) => {
        event.preventDefault();
        dropzone.classList.remove("is-dragover");
        if (event.dataTransfer?.files?.length) {
          mergeFiles(event.dataTransfer.files);
        }
      });

      if (kind === "gallery") {
        const existing = document.createElement("ul");
        existing.className = "existing-files";
        existing.setAttribute("aria-label", "Existing gallery images");
        (initialItem?.media || []).forEach((media) => {
          const existingRow = document.createElement("li");
          existingRow.className = "existing-file-row";
          existingRow.dataset.file = media.file;
          existingRow.dataset.alt = media.alt || "";

          const thumb = document.createElement("img");
          thumb.className = "file-thumb";
          thumb.src = `/preview/vv/${encodeURIComponent(media.file)}`;
          thumb.alt = media.alt || "";

          const meta = document.createElement("div");
          meta.className = "file-meta";
          const filename = document.createElement("span");
          filename.className = "file-name";
          filename.textContent = media.file;
          meta.append(filename);

          existingRow.append(
            thumb,
            meta,
            makeButton("Remove image", `Remove ${media.file} from this gallery`, () => {
              existingRow.remove();
              markDirty();
            }),
          );
          existing.append(existingRow);
        });
        block.append(existing);
      } else if (kind === "audio" && initialAudioTracks.length) {
        const existing = document.createElement("ul");
        existing.className = "existing-files existing-audio-files";
        existing.setAttribute("aria-label", "Existing audio tracks");
        initialAudioTracks.forEach((track) => {
          const existingRow = document.createElement("li");
          existingRow.className = "existing-file-row existing-audio-row";
          existingRow.dataset.file = track.file;
          const meta = document.createElement("div");
          meta.className = "file-meta";
          const filename = document.createElement("span");
          filename.className = "file-name";
          filename.textContent = track.file;
          const audio = document.createElement("audio");
          audio.controls = true;
          audio.preload = "metadata";
          audio.src = `/preview/vv/${encodeURIComponent(track.file)}`;
          meta.append(filename, audio);
          const label = document.createElement("input");
          label.type = "text";
          label.className = "audio-existing-label";
          label.value = track.title || "";
          label.placeholder = suggestFilenameLabels ? track.file : "Optional audio label";
          label.setAttribute("aria-label", `Optional label for ${track.file}`);
          label.addEventListener("input", markDirty);
          existingRow.append(
            meta,
            label,
            makeButton("Remove audio", `Remove ${track.file} from this audio group`, () => {
              existingRow.remove();
              markDirty();
            }),
          );
          existing.append(existingRow);
        });
        block.append(existing);
      } else if (kind === "document" && initialItem?.file) {
        const existing = document.createElement("div");
        existing.className = "existing-file";
        existing.dataset.file = initialItem.file;
        const text = document.createElement("p");
        text.className = "hint";
        text.textContent = `Current file: ${initialItem.file}. Choose a new file above to replace it.`;
        const action = documentAction(initialItem.file);
        const open = document.createElement("a");
        open.className = "document-file-action";
        open.href = `/preview/vv/${encodeURIComponent(initialItem.file)}`;
        open.textContent = action.label;
        if (action.download) open.download = initialItem.file;
        existing.append(text, open);
        block.append(existing);
      }
      block.append(selected);
      primaryFocusTarget = fileInput;
    }

    row.append(block);
    itemList.append(row);
    updateItemOrderUI();
    if (shouldFocus && primaryFocusTarget) {
      primaryFocusTarget.focus();
    }
    return block;
  }

  document.querySelectorAll("[data-add]").forEach((button) => {
    button.addEventListener("click", () => {
      addItem(button.dataset.add, null, true);
      markDirty();
    });
  });

  postTitle.addEventListener("input", () => {
    updateGeneratedSlug();
    markDirty();
  });
  postSlug.addEventListener("input", () => {
    slugWasEdited = postSlug.value.length > 0;
    updateGeneratedSlug();
    markDirty();
  });
  postTime.addEventListener("input", () => {
    updateUtcDisplay();
    updateGeneratedSlug();
    markDirty();
  });
  postStatus.addEventListener("change", () => {
    updateStatusControls();
    markDirty();
  });
  streamStatusActions.forEach((button) => button.addEventListener("click", () => {
    const isEditing = Boolean(form.dataset.editSlug);
    const currentlyPublished = postStatus.value === "published";
    const consequence = currentlyPublished
      ? "The post will be marked Draft in the project and remain in local previews. Build the site separately to update its output."
      : "The post will be marked Published in the project and included in the next build. It will not update output or deploy yet.";
    if (!window.confirm(`${consequence} Continue?`)) return;
    postStatus.value = currentlyPublished ? "draft" : "published";
    postStatus.dispatchEvent(new Event("change", { bubbles: true }));
    form.requestSubmit();
  }));
  streamDiscardActions.forEach((button) => button.addEventListener("click", () => {
    if (!window.confirm("Discard this unsaved post and its selected files? Nothing has been saved.")) return;
    window.parent.postMessage({ source: "folio-stream-editor", action: "discard-new" }, location.origin);
  }));
  streamDeleteActions.forEach((button) => button.addEventListener("click", async () => {
    const slug = form.dataset.editSlug;
    if (!slug) return;
    const title = postTitle.value.trim() || slug;
    if (!window.confirm(`Permanently delete “${title}” and all media owned by this post? This cannot be undone.`)) return;
    streamDeleteActions.forEach((action) => { action.disabled = true; });
    const data = new FormData();
    data.append("csrf_token", form.elements.csrf_token.value);
    data.append("confirm", "yes");
    try {
      const response = await fetch(`/api/posts/${encodeURIComponent(slug)}/delete`, {
        method: "POST",
        body: data,
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Unable to delete the post.");
      window.parent.postMessage({ source: "folio-stream-editor", action: "deleted", slug }, location.origin);
    } catch (error) {
      streamDeleteActions.forEach((action) => { action.disabled = false; });
      setBanner(statusMessage, "error", error.message || "Unable to delete the post.");
    }
  }));
  if (form.elements.summary) {
    form.elements.summary.addEventListener("input", markDirty);
  }

  if (draftModeButton) {
    draftModeButton.addEventListener("click", () => setPreviewMode("draft", true));
  }
  if (publishedModeButton) {
    publishedModeButton.addEventListener("click", () => setPreviewMode("published", true));
  }
  if (refreshPreviewButton) {
    refreshPreviewButton.addEventListener("click", (event) => {
      if (activePreviewMode === "published") {
        setPreviewMode("published", true);
      } else {
        buildAndOpenSite(event.currentTarget, true, false);
      }
    });
  }
  if (darkModeToggle) {
    darkModeToggle.addEventListener("change", async () => {
      const enabled = darkModeToggle.checked;
      darkModeToggle.setAttribute("aria-checked", String(enabled));
      darkModeToggle.disabled = true;
      setBanner(themeStatus, "busy", "Updating blog theme…");
      const formData = new FormData();
      formData.append("csrf_token", form.elements.csrf_token.value);
      formData.append("dark_mode", enabled ? "on" : "off");
      try {
        const response = await fetch("/api/settings/theme", {
          method: "PUT",
          body: formData,
        });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || "Unable to update blog dark mode.");
        }
        updateOutputSummary(result);
        setPreviewMode(activePreviewMode, true);
        setBanner(
          themeStatus,
          "success",
          result.dark_mode
            ? `Blog dark mode enabled. The local preview is updated; build ${result.output_display || outputDisplay}/ to update published output.`
            : `Blog dark mode disabled (light mode). The local preview is updated; build ${result.output_display || outputDisplay}/ to update published output.`,
        );
      } catch (error) {
        darkModeToggle.checked = !enabled;
        darkModeToggle.setAttribute("aria-checked", String(!enabled));
        setBanner(
          themeStatus,
          "error",
          error.message || "Unable to update blog dark mode.",
        );
      } finally {
        darkModeToggle.disabled = false;
      }
    });
  }

  const deployButton = document.querySelector("#deploy-button");
  const deployDialog = document.querySelector("#deploy-dialog");
  const deployConfirmButton = document.querySelector("#deploy-confirm-button");
  const deployCancelButton = document.querySelector("#deploy-cancel-button");
  const deployMessage = document.querySelector("#deploy-message");

  async function runWranglerDeploy() {
    if (!deployButton) return;
    const formData = new FormData();
    formData.append("csrf_token", form.elements.csrf_token.value);
    deployButton.disabled = true;
    setBanner(
      deployMessage,
      "busy",
      `Building ${outputDisplay}/index.html and deploying to Cloudflare Pages via Wrangler…`,
    );

    try {
      const response = await fetch("/api/deploy", {
        method: "POST",
        body: formData,
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || "Unable to deploy the site.");
      }
      setBanner(deployMessage, "success", `Deployment complete.\n${result.output}`);
    } catch (error) {
      setBanner(deployMessage, "error", error.message || "Unable to deploy the site.");
    } finally {
      deployButton.disabled = false;
    }
  }

  if (deployButton) {
    deployButton.addEventListener("click", () => {
      const projectName = deployButton.dataset.projectName;
      const branch = deployButton.dataset.branch;
      if (deployDialog && typeof deployDialog.showModal === "function") {
        deployDialog.showModal();
        return;
      }
      if (
        window.confirm(
          `Publish, build, and deploy posts already marked Published from ${outputDisplay}/ to Cloudflare Pages project ${projectName} on branch ${branch}? Drafts stay drafts and are excluded.`,
        )
      ) {
        runWranglerDeploy();
      }
    });
  }

  if (deployCancelButton && deployDialog) {
    deployCancelButton.addEventListener("click", () => deployDialog.close());
  }
  if (deployConfirmButton && deployDialog) {
    deployConfirmButton.addEventListener("click", () => {
      deployDialog.close();
      runWranglerDeploy();
    });
  }

  const buildSiteForm = document.querySelector("#build-site-form");
  const buildSiteButton = document.querySelector("#build-site-button");
  if (buildSiteForm) {
    buildSiteForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const buildSiteMessage = document.querySelector("#build-site-message");
      const formData = new FormData();
      formData.append("csrf_token", buildSiteForm.elements.csrf_token.value);
      if (buildSiteButton) buildSiteButton.disabled = true;
      setBanner(buildSiteMessage, "busy", `Building ${outputDisplay}/index.html…`);

      try {
        const response = await fetch("/api/build", {
          method: "POST",
          body: formData,
        });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || "Unable to build the published site.");
        }
        updateOutputSummary(result);
        setBanner(
          buildSiteMessage,
          "success",
          `Built ${result.published} published post(s), skipped ${result.drafts} draft(s), to ${result.output}.`,
        );
        if (activePreviewMode === "published") {
          setPreviewMode("published", true);
        }
      } catch (error) {
        setBanner(
          buildSiteMessage,
          "error",
          error.message || "Unable to build the published site.",
        );
      } finally {
        if (buildSiteButton) buildSiteButton.disabled = false;
      }
    });
  }

  async function buildAndOpenSite(button, includeDrafts, openAfterBuild = true) {
    // WebKitGTK 6 on Ubuntu 26.04 aborts inside WindowFeatures while
    // synchronously handling this popup. Desktop mode uses the existing
    // in-page preview pane instead; browser mode keeps its separate window.
    const previewWindow = desktopMode || !openAfterBuild
      ? null
      : window.open("about:blank", "_blank");
    if (previewWindow) previewWindow.opener = null;

    const builtSiteMessage = document.querySelector("#built-site-message");
    const formData = new FormData();
    formData.append("csrf_token", form.elements.csrf_token.value);
    formData.append("include_drafts", includeDrafts ? "yes" : "no");
    if (desktopMode || !openAfterBuild) formData.append("inline_preview", "yes");
    const siteType = includeDrafts ? "draft-inclusive preview" : "published site";
    button.disabled = true;
    setBanner(builtSiteMessage, "busy", `Building the ${siteType}…`);

    try {
      const response = await fetch("/api/built-site-preview", {
        method: "POST",
        body: formData,
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || "Unable to build or open the site.");
      }
      if (!includeDrafts) {
        updateOutputSummary(result);
      } else if (outputSummaryEl) {
        outputSummaryEl.textContent =
          `Draft-inclusive preview rebuilt with ${result.published} published post(s) and ${result.drafts} draft(s). ` +
          `Published output in ${outputDisplay}/ stays separate until Build.`;
      }

      if (desktopMode) {
        setPreviewMode(includeDrafts ? "draft" : "published", true);
        document.querySelector("#preview-section")?.scrollIntoView({
          behavior: "smooth",
          block: "start",
        });
        setBanner(
          builtSiteMessage,
          "success",
          `Built the ${siteType} in ${result.output} and opened it in Folio's preview pane.`,
        );
      } else if (!openAfterBuild) {
        setPreviewMode(includeDrafts ? "draft" : "published", true);
        setBanner(
          builtSiteMessage,
          "success",
          `Refreshed the ${siteType} in ${result.output}.`,
        );
      } else if (previewWindow) {
        previewWindow.location.replace(result.url);
        setBanner(
          builtSiteMessage,
          "success",
          `Built the ${siteType} in ${result.output} and opened it in a new window.`,
        );
      } else {
        const link = document.createElement("a");
        link.href = result.url;
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = `Open the ${siteType}`;
        builtSiteMessage.dataset.state = "success";
        builtSiteMessage.replaceChildren(
          document.createTextNode(
            `Built the ${siteType} in ${result.output}. Pop-ups are blocked; `,
          ),
          link,
          document.createTextNode("."),
        );
      }
    } catch (error) {
      if (previewWindow && !previewWindow.closed) previewWindow.close();
      setBanner(
        builtSiteMessage,
        "error",
        error.message || "Unable to build or open the site.",
      );
    } finally {
      button.disabled = false;
    }
  }

  document
    .querySelector("#open-built-site")
    .addEventListener("click", (event) => {
      buildAndOpenSite(event.currentTarget, false);
    });
  document
    .querySelector("#open-draft-preview")
    .addEventListener("click", (event) => {
      buildAndOpenSite(event.currentTarget, true);
    });

  const initialPost = form.dataset.initialPost
    ? JSON.parse(form.dataset.initialPost)
    : null;
  if (initialPost) {
    form.dataset.revision = initialPost._revision;
    postTitle.value = initialPost.title || "";
    postSlug.value = initialPost.slug;
    postTime.value = localDateTimeValue(new Date(initialPost.timestamp));
    form.elements.status.value = initialPost.status;
    form.elements.summary.value = initialPost.summary || "";
    slugWasEdited = true;
    itemList.replaceChildren();
        initialPost.items.forEach((item) => {
          addItem(item.type === "text" && Object.hasOwn(item, "html") ? "html" : item.type, item, false);
        });
  } else {
    postTime.value = localDateTimeValue();
  }
  updateUtcDisplay();
  updateGeneratedSlug();
  updateStatusControls();
  isDirty = false;
  notifyStreamParent();

  document.querySelector(".stream-options-toggle")?.addEventListener("click", (event) => {
    const button = event.currentTarget;
    const collapsed = form.classList.toggle("stream-options-collapsed");
    button.textContent = collapsed ? "Show options" : "Hide options";
    button.setAttribute("aria-expanded", String(!collapsed));
    notifyStreamParent();
  });

  window.addEventListener("message", (event) => {
    if (event.origin !== location.origin || event.source !== window.parent || event.data?.source !== "folio-stream") return;
    if (event.data.action === "focus") postTitle.focus();
    notifyStreamParent();
  });

  if (form.dataset.streamItem === "true") {
    form.addEventListener("focusin", () => {
      window.parent.postMessage({
        source: "folio-stream-editor",
        focused: true,
        slug: form.dataset.editSlug || "",
      }, location.origin);
    });
  }

  if (form.dataset.streamItem === "true" && "ResizeObserver" in window) {
    const streamSizeObserver = new ResizeObserver(() => notifyStreamParent());
    streamSizeObserver.observe(document.documentElement);
  }

  window.addEventListener("beforeunload", (event) => {
    if (!isDirty) return;
    event.preventDefault();
    event.returnValue = "";
  });

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      if (typeof form.requestSubmit === "function") {
        form.requestSubmit(saveButton);
      } else {
        saveButton.click();
      }
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (isSaving) return;
    updateGeneratedSlug();
    if (!form.reportValidity()) return;

    const formData = new FormData();
    formData.append("csrf_token", form.elements.csrf_token.value);
    const timestamp = timestampFromLocal(postTime.value);
    const items = [];
    const pendingUploads = [];
    let fileIndex = 0;

    for (const row of itemList.children) {
      const block = row.querySelector(".item-card");
      const kind = block.dataset.kind;
      const title = block.querySelector('[data-role="item-title"]').value;
      if (kind === "text") {
        const markdown = block.querySelector('[data-role="markdown-source"]');
        const editor = markdown || block.querySelector(".rich-editor");
        const content = markdown ? markdown.value : editor.innerHTML;
        if (!content.trim()) {
          setBanner(statusMessage, "error", "Text items cannot be empty.");
          editor.focus();
          return;
        }
        items.push(markdown
          ? { type: "text", title, text: content }
          : { type: "text", title, html: content });
        continue;
      }

      if (kind === "html") {
        const html = block.querySelector('[data-role="html-source"]').value;
        if (!html.trim()) {
          setBanner(statusMessage, "error", "HTML code cannot be empty.");
          block.querySelector('[data-role="html-source"]').focus();
          return;
        }
        items.push({ type: "text", title, html });
        continue;
      }

      if (kind === "youtube") {
        const videos = [];
        const rows = Array.from(block.querySelectorAll(".youtube-video-row"));
        for (const row of rows) {
          const videoUrl = row.querySelector('[data-role="youtube-url"]');
          const value = videoUrl.value.trim();
          if (!value) {
            setBanner(statusMessage, "error", "Enter a YouTube video URL or ID for each video.");
            videoUrl.focus();
            return;
          }
          const video = { video_url: value };
          const videoTitle = row.querySelector(".youtube-video-title").value.trim();
          if (videoTitle) video.title = videoTitle;
          videos.push(video);
        }
        if (!videos.length) {
          setBanner(statusMessage, "error", "Add at least one YouTube video.");
          block.querySelector(".youtube-add-video").focus();
          return;
        }
        items.push({ type: "youtube", title, videos });
        continue;
      }

      const files = Array.from(block.querySelector('input[type="file"]').files || []);
      if (kind === "gallery") {
        const media = Array.from(block.querySelectorAll(".existing-file-row")).map(
          (existingRow) => ({
            file: existingRow.dataset.file,
            alt: existingRow.dataset.alt || "",
          }),
        );
        if (!files.length && !media.length) {
          setBanner(statusMessage, "error", "Choose or keep at least one gallery image.");
          block.querySelector('input[type="file"]').focus();
          return;
        }
        files.forEach((file) => {
          const savedFile = block._savedUploadRefs?.get(file);
          if (savedFile) {
            media.push({ file: savedFile, alt: useImageFilenameAsAlt ? file.name : "" });
            return;
          }
          const key = `asset-${fileIndex++}`;
          formData.append(key, file, file.name);
          pendingUploads.push({
            block,
            file,
            itemIndex: items.length,
            mediaIndex: media.length,
            kind: "gallery",
          });
          media.push({ file_key: key, alt: useImageFilenameAsAlt ? file.name : "" });
        });
        items.push({ type: kind, title, media });
        continue;
      }
      if (kind === "audio") {
        const media = [];
        if (files.length) {
          const labels = Array.from(block.querySelectorAll(".audio-file-label"));
          files.forEach((file, index) => {
            const savedFile = block._savedUploadRefs?.get(file);
            const label = labels[index]?.value.trim();
            if (savedFile) {
              const track = { file: savedFile };
              if (label) track.title = label;
              media.push(track);
              return;
            }
            const key = `asset-${fileIndex++}`;
            formData.append(key, file, file.name);
            const track = { file_key: key };
            if (label) track.title = label;
            pendingUploads.push({
              block,
              file,
              itemIndex: items.length,
              mediaIndex: media.length,
              kind: "audio",
            });
            media.push(track);
          });
        } else {
          block.querySelectorAll(".existing-audio-row").forEach((row) => {
            const track = { file: row.dataset.file };
            const label = row.querySelector(".audio-existing-label")?.value.trim();
            if (label) track.title = label;
            media.push(track);
          });
        }
        if (!media.length) {
          setBanner(statusMessage, "error", "Choose at least one MP3 for each audio item.");
          block.querySelector('input[type="file"]').focus();
          return;
        }
        items.push({ type: "audio", title, media });
        continue;
      }
      const existing = block.querySelector(".existing-file");
      if (!files.length && !existing) {
        setBanner(statusMessage, "error", `Choose a file for each ${itemLabels[kind]} item.`);
        block.querySelector('input[type="file"]').focus();
        return;
      }
      if (files.length) {
        const savedFile = block._savedUploadRefs?.get(files[0]);
        if (savedFile) {
          items.push({
            type: kind,
            title,
            description: block.querySelector('[data-role="item-description"]')?.value || "",
            file: savedFile,
          });
        } else {
          const key = `asset-${fileIndex++}`;
          formData.append(key, files[0], files[0].name);
          pendingUploads.push({
            block,
            file: files[0],
            itemIndex: items.length,
            kind: "document",
          });
          items.push({
            type: kind,
            title,
            description: block.querySelector('[data-role="item-description"]')?.value || "",
            file_key: key,
          });
        }
      } else {
        items.push({
          type: kind,
          title,
          description: block.querySelector('[data-role="item-description"]')?.value || "",
          file: existing.dataset.file,
        });
      }
    }

    if (!items.length) {
      setBanner(statusMessage, "error", "Add at least one content item.");
      return;
    }

    formData.append(
      "payload",
      JSON.stringify({
        title: postTitle.value,
        slug: postSlug.value,
        timestamp,
        status: form.elements.status.value,
        summary: form.elements.summary.value,
        revision: form.dataset.revision || null,
        items,
      }),
    );
    const submittedVersion = changeVersion;
    isSaving = true;
    saveButtons.forEach((button) => { button.disabled = true; });
    if (saveProgress) saveProgress.hidden = false;
    if (saveProgressBar) saveProgressBar.removeAttribute("value");
    const hasUploads = fileIndex > 0;
    if (saveProgressLabel) {
      saveProgressLabel.textContent = hasUploads
        ? "Preparing media upload…"
        : "Saving post…";
    }
    setBanner(
      statusMessage,
      "busy",
      "Saving post…",
    );

    try {
      const editingSlug = form.dataset.editSlug;
      const result = await new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open(
          editingSlug ? "PUT" : "POST",
          editingSlug ? `/api/posts/${encodeURIComponent(editingSlug)}` : "/api/posts",
        );
        request.upload.addEventListener("progress", (progressEvent) => {
          if (!progressEvent.lengthComputable || !saveProgressLabel) return;
          const percentage = Math.round((progressEvent.loaded / progressEvent.total) * 100);
          if (saveProgressBar) saveProgressBar.value = percentage;
          saveProgressLabel.textContent = `Uploading media — ${percentage}%`;
        });
        request.upload.addEventListener("load", () => {
          if (saveProgressBar) saveProgressBar.removeAttribute("value");
          if (saveProgressLabel) {
            saveProgressLabel.textContent = hasUploads
              ? "Upload complete; saving post…"
              : "Saving post…";
          }
        });
        request.addEventListener("load", () => {
          let responseBody;
          try {
            responseBody = JSON.parse(request.responseText);
          } catch {
            reject(new Error("Folio returned an invalid response while saving."));
            return;
          }
          if (request.status < 200 || request.status >= 300) {
            if (responseBody.saved) {
              resolve(responseBody);
              return;
            }
            reject(new Error(responseBody.error || responseBody.build_error || "Unable to save post."));
            return;
          }
          resolve(responseBody);
        });
        request.addEventListener("error", () => reject(new Error("The connection to Folio was interrupted while saving.")));
        request.addEventListener("abort", () => reject(new Error("Saving was interrupted.")));
        request.send(formData);
      });
      if (result.error) {
        throw new Error(result.error || result.build_error || "Unable to save post.");
      }
      for (const pending of pendingUploads) {
        const savedItem = result.item_references?.[pending.itemIndex];
        const savedFile = pending.kind === "document"
          ? savedItem?.file
          : savedItem?.media?.[pending.mediaIndex]?.file;
        if (typeof savedFile !== "string") continue;
        pending.block._savedUploadRefs ||= new Map();
        pending.block._savedUploadRefs.set(pending.file, savedFile);
      }
      if (result.revision) form.dataset.revision = result.revision;
      if (!form.dataset.editSlug && result.slug) form.dataset.editSlug = result.slug;
      updateStatusControls();
      isDirty = changeVersion !== submittedVersion;
      notifyStreamParent(!isDirty);

      const savedPublished = form.elements.status.value === "published";
      const previewNotice = "Refresh preview to include this change.";
      if (previewMessage) {
        previewMessage.textContent = `Post saved to the project. ${previewNotice}`;
      }
      if (outputSummaryEl) {
        outputSummaryEl.textContent =
          "Save writes to the project without rebuilding generated pages. Refresh the draft preview or Build the published site to update generated output.";
      }
      setBanner(
        statusMessage,
        "success",
        savedPublished
          ? `Saved ${result.post} as Published in the project. Refresh the preview or build ${outputDisplay}/ to update generated output; nothing was deployed.`
          : `Saved draft ${result.post} to the project. Refresh the draft preview to see it; drafts are excluded from the next published build.`,
      );
    } catch (error) {
      setBanner(statusMessage, "error", error.message || "Unable to save post.");
    } finally {
      isSaving = false;
      saveButtons.forEach((button) => { button.disabled = false; });
      if (saveProgress) saveProgress.hidden = true;
    }
  });
})();
