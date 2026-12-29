(() => {
  const form = document.querySelector("#contact-form");
  if (!form) return;
  const status = document.querySelector("#contact-status");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector(".submit-button");
    button.disabled = true;
    status.textContent = "Sending…";
    try {
      const response = await fetch(form.action, { method: "POST", body: new FormData(form) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not send your message.");
      form.reset();
      status.textContent = "Message sent. Thank you.";
    } catch (error) {
      status.textContent = error.message || "Could not send your message.";
    } finally {
      button.disabled = false;
    }
  });
})();
