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
        "Settings saved. Site identity changes appear after the next build or deployment.",
      );
    } catch (error) {
      setMessage("error", error.message || "Unable to save settings.");
    } finally {
      saveButton.disabled = false;
    }
  });
})();
