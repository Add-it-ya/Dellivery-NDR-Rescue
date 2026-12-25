// Keeps an open page up to date, and shows that a click is being worked on. Every page also works without it.

const parts = (page) => [...page.querySelectorAll("[data-live]")];
let known = parts(document).map((part) => part.outerHTML);

function scrollDown() {
  document.querySelectorAll("[data-bottom]").forEach((box) => (box.scrollTop = box.scrollHeight));
}

// Every 5 seconds we load the same page again and exchange only the parts that changed on the server.
// So a half-written message stays, unless the form itself is gone, for example after a STOP.
async function refresh() {
  if (document.hidden) return;
  const answer = await fetch(location.href).catch(() => null); // no connection, we try again in 5 seconds
  if (answer?.redirected) return location.reload(); // the login has run out
  if (!answer?.ok) return;
  const fresh = parts(new DOMParser().parseFromString(await answer.text(), "text/html"));
  const old = parts(document);
  fresh.forEach((part, i) => {
    if (!old[i] || part.outerHTML === known[i]) return;
    known[i] = part.outerHTML;
    old[i].replaceWith(part);
    if ("bottom" in part.dataset) scrollDown();
  });
}

document.addEventListener("submit", (event) => {
  const text = event.target.querySelector("textarea");
  if (text) sessionStorage.setItem("draft", text.value); // if it is refused, nobody has to type it again
  const button = event.target.querySelector("button[data-busy]");
  if (!button) return;
  button.disabled = true;
  button.textContent = button.dataset.busy;
});
document.querySelector("form[data-auto]")?.addEventListener("change", (event) => event.currentTarget.submit());

const again = document.querySelector("textarea[data-again]");
if (again) again.value = sessionStorage.getItem("draft") ?? "";

scrollDown();
if (known.length) setInterval(refresh, 5000);
