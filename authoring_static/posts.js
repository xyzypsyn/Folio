(() => {
  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element)) return;
    const button = event.target.closest(".document-expand-toggle");
    if (!button) return;
    const content = button.previousElementSibling;
    if (!content?.matches(".document-content")) return;
    const expanded = button.getAttribute("aria-expanded") !== "true";
    content.classList.toggle("document-content--collapsed", !expanded);
    button.setAttribute("aria-expanded", String(expanded));
    button.textContent = expanded ? "Show less" : "Read more";
  });

  function setBanner(element, state, text) {
    if (!element) return;
    element.textContent = text;
    if (state) {
      element.dataset.state = state;
    } else {
      delete element.dataset.state;
    }
  }

  const buildSiteForm = document.querySelector("#build-site-form");
  if (buildSiteForm) {
    buildSiteForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const buildButton = buildSiteForm.querySelector("button");
      const buildSiteMessage = document.querySelector("#build-site-message");
      const formData = new FormData();
      formData.append("csrf_token", buildSiteForm.elements.csrf_token.value);
      buildButton.disabled = true;
      setBanner(buildSiteMessage, "busy", "Building the published site…");

      try {
        const response = await fetch("/api/build", {
          method: "POST",
          body: formData,
        });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || "Unable to build the published site.");
        }
        setBanner(
          buildSiteMessage,
          "success",
          `Built ${result.published} published post(s), skipped ${result.drafts} draft(s), to ${result.output}.`,
        );
      } catch (error) {
        setBanner(
          buildSiteMessage,
          "error",
          error.message || "Unable to build the published site.",
        );
      } finally {
        buildButton.disabled = false;
      }
    });
  }

  document.querySelectorAll(".post-view-toggle").forEach((button) => {
    button.addEventListener("click", () => {
      const preview = document.getElementById(button.getAttribute("aria-controls"));
      if (!preview) return;
      const opening = preview.hidden;
      preview.hidden = !opening;
      button.setAttribute("aria-expanded", String(opening));
      button.textContent = opening ? "Hide post" : "View post";
    });
  });

  document.querySelectorAll(".post-status-form").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const article = form.closest("article");
      const statusButton = form.querySelector("button");
      const statusBadge = article?.querySelector(".post-status");
      const actionMessage = article?.querySelector(".post-action-message");
      const targetStatus = form.elements.status.value;
      const previousLabel = statusButton.textContent.trim();

      statusButton.disabled = true;
      statusButton.textContent =
        targetStatus === "published" ? "Publishing…" : "Reverting to draft…";
      setBanner(
        actionMessage,
        "busy",
        targetStatus === "published"
          ? "Publishing post and updating index.html…"
          : "Reverting post to draft and updating index.html…",
      );

      try {
        const response = await fetch(form.dataset.apiAction, {
          method: "POST",
          body: new FormData(form),
        });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || "Unable to update post status.");
        }

        const nowPublished = result.status === "published";
        if (statusBadge) {
          statusBadge.textContent = result.status;
          statusBadge.className = `post-status post-status--${result.status}`;
        }
        form.elements.status.value = nowPublished ? "draft" : "published";
        statusButton.textContent = nowPublished ? "Revert to draft" : "Publish";
        statusButton.className = nowPublished ? "secondary" : "primary";
        const display = result.output_display || "build";
        setBanner(
          actionMessage,
          "success",
          nowPublished
            ? `Marked Published in the project. Build ${display}/ to update the site; nothing was deployed.`
            : `Reverted to draft in the project. Build ${display}/ to update the site; nothing was deployed.`,
        );
      } catch (error) {
        statusButton.textContent = previousLabel;
        setBanner(
          actionMessage,
          "error",
          error.message || "Unable to update post status.",
        );
      } finally {
        statusButton.disabled = false;
      }
    });
  });

  document.querySelectorAll(".delete-post-form").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      if (form.dataset.confirmed === "true") return;
      event.preventDefault();

      const title = form.dataset.postTitle || "this post";
      if (
        !window.confirm(
          `Permanently delete "${title}" and all media owned by this post? This cannot be undone.`,
        )
      ) {
        return;
      }

      form.dataset.confirmed = "true";
      form.elements.confirm.value = "yes";
      const deleteButton = form.querySelector("button");
      const deleteMessage = form
        .closest("article")
        ?.querySelector(".delete-post-message");
      deleteButton.disabled = true;

      try {
        const response = await fetch(form.dataset.apiAction, {
          method: "POST",
          body: new FormData(form),
        });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || "Unable to delete the post.");
        }
        window.location.assign(
          document.body.classList.contains("desktop-workspace")
            ? "/posts?desktop=1"
            : "/posts",
        );
      } catch (error) {
        form.dataset.confirmed = "false";
        form.elements.confirm.value = "";
        deleteButton.disabled = false;
        setBanner(
          deleteMessage,
          "error",
          error.message || "Unable to delete the post.",
        );
      }
    });
  });
})();
