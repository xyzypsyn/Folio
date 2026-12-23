(() => {
  const main = document.querySelector(".desktop-preview-main");
  const frame = document.querySelector("#dedicated-preview-frame");
  const description = document.querySelector("#dedicated-preview-description");
  const summary = document.querySelector("#preview-output-summary");
  const buildStatus = document.querySelector("#dedicated-build-status");
  const deployStatus = document.querySelector("#dedicated-deploy-status");
  const deployDetails = document.querySelector("#dedicated-deploy-details");
  const deployProgress = document.querySelector("#dedicated-deploy-progress");
  const deployOutput = document.querySelector("#dedicated-deploy-output");
  const openBrowserLink = document.querySelector("#dedicated-preview-open-browser");
  const dialog = document.querySelector("#dedicated-deploy-dialog");
  const deployButton = document.querySelector("#dedicated-deploy-button");
  const cancelDeployButton = document.querySelector("#dedicated-deploy-cancel");
  const confirmDeployButton = document.querySelector("#dedicated-deploy-confirm");
  const csrf = main.dataset.csrfToken;
  let mode = "draft";
  let previewRequest = 0;
  let deploymentRunning = false;
  let deploymentFinished = false;

  frame.addEventListener("load", () => {
    frame.contentWindow?.scrollTo(0, 0);
  });

  function status(node, state, text) {
    node.textContent = text;
    if (state) node.dataset.state = state;
    else delete node.dataset.state;
  }

  async function showMode(nextMode) {
    const requestId = ++previewRequest;
    mode = nextMode === "published" ? "published" : "draft";
    document.querySelectorAll("[data-preview-mode]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.previewMode === mode));
    });
    const previewPath = mode === "published" ? "/published-preview/" : "/preview/";
    const refreshButton = document.querySelector("#dedicated-preview-refresh");
    if (mode === "published") {
      const hasOutput = main.dataset.indexExists === "true";
      const outputIsStale = main.dataset.outputStale === "true";
      description.textContent = hasOutput
        ? `Last built published output from ${main.dataset.output}/index.html. Drafts are excluded.`
        : `No published output exists at ${main.dataset.output}/index.html. Build the published site first.`;
      if (openBrowserLink) {
        openBrowserLink.href = previewPath;
        openBrowserLink.hidden = !hasOutput;
      }
      if (refreshButton) refreshButton.disabled = false;
      if (hasOutput) {
        frame.src = `${previewPath}?refresh=${Date.now()}`;
        status(buildStatus, outputIsStale ? "" : "success", outputIsStale
          ? "Showing the last published build. Source changes need a build."
          : "Showing the last published build.");
      } else {
        frame.src = "about:blank";
        status(buildStatus, "error", `Build ${main.dataset.output}/ before previewing published output.`);
      }
      return;
    }

    description.textContent = "Draft preview includes drafts and published posts. Drafts are excluded from the published site.";
    if (openBrowserLink) {
      openBrowserLink.href = previewPath;
      openBrowserLink.hidden = false;
    }
    frame.src = "about:blank";
    if (refreshButton) refreshButton.disabled = true;
    status(buildStatus, "busy", `Refreshing ${mode} preview…`);
    const body = new FormData();
    body.append("csrf_token", csrf);
    body.append("include_drafts", mode === "draft" ? "yes" : "no");
    body.append("inline_preview", "yes");
    try {
      const response = await fetch("/api/built-site-preview", { method: "POST", body });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Preview refresh failed.");
      if (requestId !== previewRequest) return;
      frame.src = `${previewPath}?refresh=${Date.now()}`;
      status(buildStatus, "success", "Draft preview refreshed.");
    } catch (error) {
      if (requestId === previewRequest) {
        status(buildStatus, "error", error.message || "Preview refresh failed.");
      }
    } finally {
      if (requestId === previewRequest && refreshButton) refreshButton.disabled = false;
    }
  }

  document.querySelectorAll("[data-preview-mode]").forEach((button) => {
    button.addEventListener("click", () => showMode(button.dataset.previewMode));
  });
  document.querySelector("#dedicated-preview-refresh")?.addEventListener("click", () => showMode(mode));

  document.querySelector("#preview-build-published")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    status(buildStatus, "busy", `Building ${main.dataset.output}/index.html…`);
    const body = new FormData();
    body.append("csrf_token", csrf);
    try {
      const response = await fetch("/api/build", { method: "POST", body });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Build failed.");
      main.dataset.indexExists = String(result.index_exists !== false);
      main.dataset.outputStale = String(Boolean(result.output_stale));
      summary.textContent = result.output_stale
        ? `${result.output_display}/index.html needs a build — ${result.published} published post(s), ${result.drafts} draft(s).`
        : `${result.output_display}/index.html is up to date — ${result.published} published post(s), ${result.drafts} draft(s).`;
      status(buildStatus, "success", `Built published site to ${result.output}.`);
      if (mode === "published") await showMode("published");
    } catch (error) {
      status(buildStatus, "error", error.message || "Build failed.");
    } finally {
      button.disabled = false;
    }
  });

  deployButton?.addEventListener("click", () => {
    if (!deploymentRunning) {
      deploymentFinished = false;
      confirmDeployButton.textContent = "Confirm & deploy";
      confirmDeployButton.disabled = false;
      if (cancelDeployButton) {
        cancelDeployButton.hidden = false;
        cancelDeployButton.disabled = false;
      }
      status(deployStatus, "", "");
      deployDetails.hidden = true;
      deployOutput.textContent = "";
      deployProgress.removeAttribute("value");
    }
    dialog.showModal();
  });
  cancelDeployButton?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (deploymentRunning) event.preventDefault();
  });
  confirmDeployButton?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (deploymentFinished) {
      dialog.close();
      return;
    }
    if (deploymentRunning) return;
    deploymentRunning = true;
    button.disabled = true;
    if (cancelDeployButton) cancelDeployButton.disabled = true;
    if (deployButton) deployButton.disabled = true;
    status(deployStatus, "busy", "Publishing the marked posts, building the site, and deploying…");
    deployDetails.hidden = false;
    deployOutput.textContent = "";
    deployProgress.removeAttribute("value");
    const body = new FormData();
    body.append("csrf_token", csrf);
    try {
      const response = await fetch("/api/deploy/stream", { method: "POST", body });
      if (!response.ok) {
        let result = {};
        try { result = await response.json(); } catch { /* Keep the HTTP fallback below. */ }
        throw new Error(result.error || `Deployment failed (${response.status}).`);
      }
      if (!response.body) throw new Error("Deployment streaming is unavailable in this browser.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let completed = false;
      const appendLine = (line) => {
        deployOutput.textContent += `${line}\n`;
        const lines = deployOutput.textContent.split("\n");
        if (lines.length > 600) deployOutput.textContent = lines.slice(-600).join("\n");
        deployOutput.scrollTop = deployOutput.scrollHeight;
        const upload = line.match(/Uploading[^\n]*\((\d+)\s*\/\s*(\d+)\)/i);
        if (upload) {
          const uploaded = Number(upload[1]);
          const total = Number(upload[2]);
          if (total > 0) {
            deployProgress.max = 100;
            deployProgress.value = Math.min(94, 5 + Math.round((uploaded / total) * 85));
            status(deployStatus, "busy", `Uploading files: ${uploaded} of ${total}…`);
          }
        } else if (/uploading functions bundle/i.test(line)) {
          deployProgress.max = 100;
          deployProgress.value = Math.max(deployProgress.value, 95);
          status(deployStatus, "busy", "Uploading Functions bundle…");
        } else if (/deploying/i.test(line)) {
          deployProgress.max = 100;
          deployProgress.value = Math.max(deployProgress.value, 97);
          status(deployStatus, "busy", "Cloudflare is deploying the uploaded site…");
        }
      };
      const handleMessage = (rawLine) => {
        if (!rawLine.trim()) return;
        const message = JSON.parse(rawLine);
        if (message.type === "output") appendLine(message.line);
        if (message.type === "error") throw new Error(message.error || "Deployment failed.");
        if (message.type === "complete") completed = true;
      };
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        const chunks = buffer.split("\n");
        buffer = chunks.pop() || "";
        chunks.forEach(handleMessage);
        if (done) break;
      }
      if (buffer.trim()) handleMessage(buffer);
      if (!completed) throw new Error("Deployment output ended before Folio received a completion result.");
      deployProgress.max = 100;
      deployProgress.value = 100;
      status(deployStatus, "success", "Deployment complete.");
    } catch (error) {
      const message = error.message || "Deployment failed.";
      status(deployStatus, "error", message);
      deployOutput.textContent += `ERROR: ${message}\n`;
      deployOutput.scrollTop = deployOutput.scrollHeight;
    } finally {
      deploymentRunning = false;
      deploymentFinished = true;
      button.disabled = false;
      button.textContent = "Close";
      if (cancelDeployButton) cancelDeployButton.hidden = true;
      if (deployButton) deployButton.disabled = false;
    }
  });
})();
