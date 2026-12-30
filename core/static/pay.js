document.addEventListener("click", async e => {
  const b = e.target.closest("button.buy");
  if (!b) return;
  const info = b.parentElement.querySelector(".payinfo");
  const token = document.cookie.match(/csrftoken=([^;]+)/)?.[1] || "";
  const post = async (url, data) => (await fetch(url, {method: "POST", headers: {"X-CSRFToken": token},
    body: new URLSearchParams(data)})).json();
  b.disabled = true;
  try {
    const order = await post(b.dataset.url, {});
    if (order.error) throw new Error(order.error);
    if (order.test_paid) return location.reload();
    if (!window.Razorpay) await new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = "https://checkout.razorpay.com/v1/checkout.js";
      s.onload = ok; s.onerror = () => fail(new Error("Could not open the payment page."));
      document.head.append(s);
    });
    new window.Razorpay({...order, currency: "INR",
      handler: async r => {
        const d = await post("/paid/", r);
        if (d.ok) location.reload(); else info.textContent = d.error;
      },
      modal: {ondismiss: () => { b.disabled = false; }}
    }).open();
  } catch (err) {
    info.textContent = err.message || "Something went wrong.";
    b.disabled = false;
  }
});
