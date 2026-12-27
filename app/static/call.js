// The call in the browser. web-call.min.js is Bolna's own script (MIT license), it carries the sound.

let call = null;
let over = 0; // seconds since the page shows the goodbye

async function answer(button) {
  button.disabled = true;
  tell("");
  try {
    const microphone = await navigator.mediaDevices.getUserMedia({ audio: true }); // ask before the call begins
    microphone.getTracks().forEach((track) => track.stop());
  } catch {
    button.disabled = false;
    return tell("The call needs your microphone. Please allow it in the browser and press Accept again.");
  }
  call = new BolnaWebCall({ sessionUrl: button.dataset.accept });
  const tooLong = setTimeout(() => call?.stop(), 90_000); // Bolna's own limit works only on phones. See cost.CALL_SECONDS
  const goodbye = setInterval(() => {
    if (!document.querySelector("[data-goodbye]")) return (over = 0);
    if (++over === 10) call?.stop(); // the goodbye has been spoken, and the customer asked for nothing more
  }, 1000);
  call.on("call-end", () => {
    clearTimeout(tooLong);
    clearInterval(goodbye);
    call = null;
  });
  call.start().catch(() => tell("The call could not be connected. You can go on in the chat."));
}

const tell = (text) => (document.querySelector("[data-call-problem]").textContent = text);

document.addEventListener("click", (event) => {
  if (event.target.matches("[data-accept]")) answer(event.target);
  if (event.target.matches("[data-hang-up]")) call?.stop();
});
