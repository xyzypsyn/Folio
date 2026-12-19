(() => {
  const form = document.querySelector("#submit-form");
  if (!form) return;
  const name = form.elements.namedItem("name");
  const anonymous = form.elements.namedItem("anonymous");
  const status = document.querySelector("#submit-status");
  anonymous.addEventListener("change", () => {
    name.required = !anonymous.checked;
    name.disabled = anonymous.checked;
    if (anonymous.checked) name.value = "";
  });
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
      name.disabled = false;
      name.required = true;
      status.textContent = "Submitted. Thank you.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
})();
