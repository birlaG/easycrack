function wireDoubt() {
  const f = document.querySelector("#doubt");
  if (!f) return;
  f.onsubmit = async e => {
    e.preventDefault();
    const box = f.querySelector("textarea"), send = f.querySelector("button");
    send.disabled = true; send.textContent = "Thinking…";
    let d;
    try {
      const r = await fetch(f.dataset.url, {method: "POST",
        headers: {"X-CSRFToken": f.querySelector("[name=csrfmiddlewaretoken]").value},
        body: new URLSearchParams({ask: box.value})});
      d = await r.json();
    } catch { d = {error: "Something went wrong. Please try again."}; }
    const p = document.createElement("p"); p.className = "pre";
    p.textContent = d.error ? d.error : "You: " + box.value + "\n" + d.reply + (d.message ? "\n\n→ " + d.message : "");
    document.querySelector("#replies").append(p);
    // d.html is rendered and escaped by the server template
    if (d.html) document.querySelector("#additions").insertAdjacentHTML("beforeend", d.html);
    if (!d.error) box.value = "";
    send.disabled = false; send.textContent = "Ask";
  };
}
