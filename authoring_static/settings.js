(() => {
  const form = document.querySelector("#settings-form");
  const pagesEnabled = document.querySelector("#pages-enabled");
  const pagesProject = document.querySelector("#pages-project");
  const pagesBranch = document.querySelector("#pages-branch");
  const message = document.querySelector("#settings-message");
  const refreshButton = document.querySelector("#refresh-pages-projects");
  const createButton = document.querySelector("#create-pages-project");
  const newProject = document.querySelector("#new-pages-project");
  const logoButton = document.querySelector("#choose-site-logo");
  const logoInput = document.querySelector("#site-logo");
  const logoSelection = document.querySelector("#site-logo-selection");
  const emptySiteButton = document.querySelector("#empty-site-button");
  const emptySiteKeepData = document.querySelector("#empty-site-keep-data");
  const emptySiteMessage = document.querySelector("#empty-site-message");
  const emptySiteStatus = document.querySelector("#empty-site-status");
  const wranglerD1Button = document.querySelector("#check-wrangler-d1");
  const wranglerD1Status = document.querySelector("#wrangler-d1-status");
  const wranglerD1List = document.querySelector("#wrangler-d1-list");

  logoButton.addEventListener("click", () => logoInput.click());
  logoInput.addEventListener("change", () => {
    logoSelection.textContent = logoInput.files[0]
      ? `Selected: ${logoInput.files[0].name}`
      : "";
  });

  function setMessage(state, text) {
    message.textContent = text;
    if (state) {
      message.dataset.state = state;
    } else {
      delete message.dataset.state;
    }
  }

  function setEmptySiteStatus(state, text) {
    emptySiteStatus.textContent = text;
    if (state) emptySiteStatus.dataset.state = state;
    else delete emptySiteStatus.dataset.state;
  }

  function setWranglerD1Status(state, text) {
    wranglerD1Status.textContent = text;
    if (state) wranglerD1Status.dataset.state = state;
    else delete wranglerD1Status.dataset.state;
  }

  function renderD1List(databases, configured = {}) {
    wranglerD1List.replaceChildren();
    if (!databases.length) {
      const empty = document.createElement("li");
      empty.textContent = "No D1 databases were found.";
      wranglerD1List.append(empty);
    }
    const names = new Set(databases.map((database) => database.name));
    for (const database of databases) {
      const item = document.createElement("li");
      item.textContent = database.name;
      wranglerD1List.append(item);
    }
    const labels = { submissions: "Submit", contact: "Contact", guestbook: "Guestbook" };
    for (const [feature, entry] of Object.entries(configured)) {
      const item = document.createElement("li");
      const databaseFound = entry.found ?? names.has(entry.name);
      const state = !databaseFound
        ? "not found in this Wrangler account"
        : entry.schema_ready
          ? "database and schema ready"
          : "database found; required schema missing or inaccessible";
      item.textContent = `${labels[feature] || feature}: ${entry.name} — ${state}`;
      wranglerD1List.append(item);
    }
  }

  wranglerD1Button.addEventListener("click", async () => {
    wranglerD1Button.disabled = true;
    wranglerD1Button.setAttribute("aria-busy", "true");
    setWranglerD1Status("busy", "Checking Wrangler login and D1 databases…");
    const data = new FormData();
    data.append("csrf_token", form.elements.csrf_token.value);
    try {
      const response = await fetch("/api/settings/wrangler-status", { method: "POST", body: data });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not check Wrangler status.");
      renderD1List(result.databases || [], result.configured || {});
      setWranglerD1Status(result.database_listed ? "success" : "error", result.message);
    } catch (error) {
      setWranglerD1Status("error", error.message || "Could not check Wrangler status.");
    } finally {
      wranglerD1Button.disabled = false;
      wranglerD1Button.removeAttribute("aria-busy");
    }
  });

  document.querySelectorAll("[data-feature][id$='-d1']").forEach((button) => {
    button.addEventListener("click", async () => {
      const feature = button.dataset.feature;
      const inputId = {
        submissions: "submissions-database",
        contact: "contact-database",
        guestbook: "guestbook-database",
      }[feature];
      const input = document.getElementById(inputId);
      const name = input.value.trim();
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(name)) {
        input.setCustomValidity("Use 1 to 64 letters, digits, hyphens, or underscores.");
        input.reportValidity();
        input.addEventListener("input", () => input.setCustomValidity(""), { once: true });
        return;
      }
      const label = { submissions: "Submit", contact: "Contact", guestbook: "Guestbook" }[feature];
      if (!window.confirm(
        `Set up remote Cloudflare D1 database “${name}” for ${label}? Folio will create it if it does not exist, ` +
        "or initialize it if its schema is missing. This changes the logged-in Cloudflare account and does not configure Pages bindings."
      )) return;
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      setWranglerD1Status("busy", `Creating and initializing the ${label} database…`);
      const data = new FormData();
      data.append("csrf_token", form.elements.csrf_token.value);
      data.append("confirm", "yes");
      data.append("feature", feature);
      data.append("database_name", name);
      try {
        const response = await fetch("/api/settings/d1/create", { method: "POST", body: data });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || `Could not set up the ${label} database.`);
        input.value = result.database_name;
        const setupMessage = result.already_ready
          ? `${label} D1 was already initialized and is now selected in Folio.`
          : result.created
            ? `${label} D1 created and initialized.`
            : `${label} D1 initialized.`;
        setWranglerD1Status("success", `${setupMessage} Configure its Pages binding, then redeploy.`);
        wranglerD1Button.click();
      } catch (error) {
        setWranglerD1Status("error", error.message || `Could not set up the ${label} database.`);
      } finally {
        button.disabled = false;
        button.removeAttribute("aria-busy");
      }
    });
  });

  emptySiteButton.addEventListener("click", async () => {
    const keepData = emptySiteKeepData.checked;
    const consequences = keepData
      ? "This replaces the local published build with an empty index and keeps posts, media, and revisions in this project."
      : "This deletes all source posts, media, and their revision history, then replaces the local published build with an empty index. Site settings and branding remain.";
    const messageText = emptySiteMessage.value.trim();
    const messageLine = messageText ? ` The empty index will display: “${messageText}”.` : "";
    const deployConsequence = " A later Deploy rebuilds from source and uploads all posts still marked Published. This temporary empty index and message are not deployed.";
    if (!window.confirm(`${consequences}${messageLine} The live Cloudflare site will not change until you deploy.${deployConsequence} Continue?`)) return;

    const data = new FormData();
    data.append("csrf_token", form.elements.csrf_token.value);
    data.append("confirm", "yes");
    data.append("keep_data", keepData ? "yes" : "no");
    data.append("message", emptySiteMessage.value);
    emptySiteButton.disabled = true;
    setEmptySiteStatus("busy", "Building the empty site…");
    try {
      const response = await fetch("/api/site/empty", { method: "POST", body: data });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Unable to clear the site.");
      setEmptySiteStatus(
        "success",
        result.kept_data
          ? `Built an empty index in ${result.output}. Project content was kept. Nothing was deployed.`
          : `Built an empty index in ${result.output}. Posts, media, and revisions were deleted. Nothing was deployed.`,
      );
    } catch (error) {
      setEmptySiteStatus("error", error.message || "Unable to clear the site.");
    } finally {
      emptySiteButton.disabled = false;
    }
  });

  function updateDeploymentFields() {
    pagesProject.required = pagesEnabled.checked;
    pagesBranch.required = pagesEnabled.checked;
  }

  pagesEnabled.addEventListener("change", updateDeploymentFields);
  pagesProject.addEventListener("change", () => {
    const option = pagesProject.selectedOptions[0];
    pagesBranch.value = option?.dataset.productionBranch || "main";
  });
  updateDeploymentFields();

  refreshButton.addEventListener("click", async () => {
    const data = new FormData();
    data.append("csrf_token", form.elements.csrf_token.value);
    refreshButton.disabled = true;
    refreshButton.setAttribute("aria-busy", "true");
    refreshButton.textContent = "Loading Pages projects…";
    setMessage("busy", "Loading projects from Wrangler…");
    try {
      const response = await fetch("/api/settings/pages-projects", {
        method: "POST",
        body: data,
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || "Unable to load Pages projects.");
      }

      const current = pagesProject.value || pagesProject.dataset.currentProject;
      pagesProject.replaceChildren();
      if (!result.projects.length) {
        pagesProject.add(new Option("No Pages projects found", ""));
        setMessage(
          "error",
          "No Pages projects were returned for the logged-in account. Check `wrangler whoami` and project access.",
        );
        return;
      }
      result.projects.forEach((project) => {
        const option = new Option(project.name, project.name);
        option.dataset.productionBranch = project.production_branch || "";
        pagesProject.add(option);
      });
      if (current && result.projects.some((project) => project.name === current)) {
        pagesProject.value = current;
      } else if (result.projects.length) {
        pagesProject.selectedIndex = 0;
      }
      const selected = pagesProject.selectedOptions[0];
      pagesBranch.value = selected?.dataset.productionBranch || "main";
      setMessage("success", `${result.projects.length} Pages project(s) loaded.`);
    } catch (error) {
      const detail = error.message || "Unable to load Pages projects.";
      setMessage(
        "error",
        `${detail} Check login with \`wrangler whoami\` and listing with \`wrangler pages project list --json\`.`,
      );
    } finally {
      refreshButton.disabled = false;
      refreshButton.removeAttribute("aria-busy");
      refreshButton.textContent = "Load Pages projects from Wrangler";
    }
  });

  createButton.addEventListener("click", async () => {
    const name = newProject.value.trim();
    if (!name || !newProject.checkValidity()) {
      newProject.reportValidity();
      return;
    }
    const branch = pagesBranch.value.trim() || "main";
    if (!window.confirm(`Create Cloudflare Pages project “${name}” with production branch “${branch}”?`)) return;
    const data = new FormData();
    data.append("csrf_token", form.elements.csrf_token.value);
    data.append("confirm", "yes");
    data.append("project_name", name);
    data.append("branch", branch);
    createButton.disabled = true;
    setMessage("busy", "Creating Pages project with Wrangler…");
    try {
      const response = await fetch("/api/settings/pages-projects/create", {
        method: "POST",
        body: data,
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Unable to create Pages project.");
      const project = result.project;
      const option = new Option(project.name, project.name);
      option.dataset.productionBranch = project.production_branch;
      pagesProject.add(option);
      pagesProject.value = project.name;
      pagesProject.dataset.currentProject = project.name;
      pagesBranch.value = project.production_branch;
      pagesEnabled.checked = true;
      updateDeploymentFields();
      newProject.value = "";
      const address = project.domain ? ` https://${project.domain}` : " Check Cloudflare Pages for its address.";
      setMessage("success", `Pages project created and saved in Folio.${address} Deploy separately to publish.`);
    } catch (error) {
      setMessage("error", error.message || "Unable to create Pages project.");
    } finally {
      createButton.disabled = false;
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    updateDeploymentFields();
    if (!form.reportValidity()) return;

    const saveButton = form.querySelector('button[type="submit"]');
    saveButton.disabled = true;
    setMessage("busy", "Saving settings…");
    try {
      const response = await fetch("/api/settings", {
        method: "PUT",
        body: new FormData(form),
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || "Unable to save settings.");
      }
      setMessage(
        "success",
        "Settings saved.",
      );
    } catch (error) {
      setMessage("error", error.message || "Unable to save settings.");
    } finally {
      saveButton.disabled = false;
    }
  });
})();
