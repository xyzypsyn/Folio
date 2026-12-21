(() => {
  const form = document.querySelector("#submit-form");
  if (!form) return;
  const name = form.elements.namedItem("name");
  const status = document.querySelector("#submit-status");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector(".submit-button");
    button.disabled = true;
    status.textContent = "Sending…";
    try {
      const response = await fetch(form.action, { method: "POST", body: new FormData(form) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not send your submission.");
      form.reset();
      status.textContent = "Submitted. Thank you.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
})();
