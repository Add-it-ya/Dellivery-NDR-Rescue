// Keeps an open page up to date, and shows that a click is being worked on. Every page also works without it.

const parts = (page) => [...page.querySelectorAll("[data-live]")];
const isChat = document.querySelector("[data-chat]") !== null; // the page of a customer
let known = parts(document).map((part) => part.outerHTML);
let sending = false;

function scrollDown() {
  document.querySelectorAll("[data-bottom]").forEach((box) => (box.scrollTop = box.scrollHeight));
}

// Every few seconds we load the same page again and exchange only the parts that changed on the server.
// So a half-written message stays, unless the form itself is gone, for example after a STOP.
async function refresh() {
  if (document.hidden || sending) return;
  const answer = await fetch(location.href).catch(() => null); // no connection, we try again in some seconds
  if (answer?.redirected) return location.reload(); // the login has run out
  if (answer?.ok && !sending) exchange(await read(answer));
}

const read = async (answer) => new DOMParser().parseFromString(await answer.text(), "text/html");

function exchange(page) {
  const old = parts(document);
  parts(page).forEach((part, i) => {
    if (!old[i] || part.outerHTML === known[i]) return;
    known[i] = part.outerHTML;
    old[i].replaceWith(part);
    if ("bottom" in part.dataset) scrollDown();
  });
}

// A customer sends a message. It appears at once, and the answer comes without loading the page anew.
async function send(form) {
  if (sending) return; // one message at a time
  sending = true;
  const box = form.querySelector("textarea"), text = form.elements.text.value;
  const state = document.querySelector("[data-typing]");
  state.dataset.usual ??= state.textContent;
  const bubble = document.createElement("div");
  bubble.className = "message customer";
  bubble.append(Object.assign(document.createElement("p"), { textContent: text })); // as text, never as HTML
  if (text.trim()) document.querySelector(".messages").append(bubble);
  scrollDown();
  const body = new FormData(form); // before we empty the box
  if (box) box.value = "";
  state.textContent = state.dataset.typing;
  const answer = await fetch(form.action, { method: "POST", body }).catch(() => null);
  const page = answer && (await read(answer).catch(() => null));
  const problem = page?.querySelector("[data-problem]"); // every page of a chat has this place
  if (!answer?.ok) {
    bubble.remove();
    if (box && !box.value) box.value = text; // so nobody has to type it again
  }
  if (problem) {
    document.querySelector("[data-problem]").replaceWith(problem);
    if (answer.ok) known[0] = ""; // our own bubble goes, the one from the server comes
    exchange(page);
  }
  state.textContent = problem ? state.dataset.usual : state.dataset.failed;
  sending = false;
}

document.addEventListener("submit", (event) => {
  if ("chat" in event.target.dataset) {
    event.preventDefault();
    return send(event.target);
  }
  const text = event.target.querySelector("textarea");
  if (text) sessionStorage.setItem("draft", text.value); // if it is refused, nobody has to type it again
  const button = event.target.querySelector("button[data-busy]");
  if (!button) return;
  button.disabled = true;
  button.textContent = button.dataset.busy;
});
document.querySelector("form[data-auto]")?.addEventListener("change", (event) => event.currentTarget.submit());
document.querySelector("form[data-chat] textarea")?.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return; // isComposing: a Hindi word is not finished
  event.preventDefault();
  event.target.form.requestSubmit();
});

const again = document.querySelector("textarea[data-again]");
if (again) again.value = sessionStorage.getItem("draft") ?? "";

scrollDown();
// "Back" can bring a page out of the memory of the browser, with a button that still says "Starting"
addEventListener("pageshow", (event) => event.persisted && location.reload());
if (known.length) {
  setInterval(refresh, isChat ? 2000 : 5000);
  document.addEventListener("visibilitychange", refresh); // somebody comes back from another tab
}
