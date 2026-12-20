(() => {
  const main = document.querySelector(".desktop-preview-main");
  const frame = document.querySelector("#dedicated-preview-frame");
  const description = document.querySelector("#dedicated-preview-description");
  const summary = document.querySelector("#preview-output-summary");
  const buildStatus = document.querySelector("#dedicated-build-status");
  const deployStatus = document.querySelector("#dedicated-deploy-status");
  const dialog = document.querySelector("#dedicated-deploy-dialog");
  const deployButton = document.querySelector("#dedicated-deploy-button");
  const csrf = main.dataset.csrfToken;
  let mode = "draft";

  frame.addEventListener("load", () => {
    frame.contentWindow?.scrollTo(0, 0);
  });

  function status(node, state, text) {
    node.textContent = text;
    if (state) node.dataset.state = state;
    else delete node.dataset.state;
  }

  function showMode(nextMode) {
    mode = nextMode === "published" ? "published" : "draft";
    document.querySelectorAll("[data-preview-mode]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.previewMode === mode));
    });
    description.textContent = mode === "published"
      ? `Published output from ${main.dataset.output}/index.html. Drafts are excluded.`
      : "Draft preview includes drafts and published posts. Drafts are excluded from the published site.";
    frame.src = `${mode === "published" ? "/published-preview/" : "/preview/"}?refresh=${Date.now()}`;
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
      summary.textContent = `${result.output_display}/index.html is ready — ${result.published} published post(s), ${result.drafts} draft(s).`;
      status(buildStatus, "success", `Built published site to ${result.output}.`);
      if (mode === "published") showMode("published");
    } catch (error) {
      status(buildStatus, "error", error.message || "Build failed.");
    } finally {
      button.disabled = false;
    }
  });

  deployButton?.addEventListener("click", () => dialog.showModal());
  document.querySelector("#dedicated-deploy-cancel")?.addEventListener("click", () => dialog.close());
  document.querySelector("#dedicated-deploy-confirm")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    status(deployStatus, "busy", "Building and deploying the published site…");
    const body = new FormData();
    body.append("csrf_token", csrf);
    try {
      const response = await fetch("/api/deploy", { method: "POST", body });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Deployment failed.");
      status(deployStatus, "success", `Deployment complete. ${result.output || ""}`);
      dialog.close();
    } catch (error) {
      status(deployStatus, "error", error.message || "Deployment failed.");
    } finally {
      button.disabled = false;
    }
  });
})();
