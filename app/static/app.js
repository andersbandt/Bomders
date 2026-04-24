// Minimal fetch-based inline edit helpers.
// Any <input class="inline-edit"> with data-url + data-field will PATCH on change.

function flash(el, ok) {
  const cls = ok ? "flash-saved" : "flash-error";
  el.classList.add(cls);
  setTimeout(() => el.classList.remove(cls), 600);
}

async function patchField(input) {
  const url = input.dataset.url;
  const field = input.dataset.field;
  const payload = {};
  payload[field] = input.value;
  try {
    const r = await fetch(url, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    flash(input, r.ok);
    if (!r.ok) {
      const text = await r.text();
      console.error("PATCH failed", r.status, text);
    }
  } catch (err) {
    flash(input, false);
    console.error(err);
  }
}

async function deleteRow(btn) {
  if (!confirm("Delete this line?")) return;
  const url = btn.dataset.url;
  const row = btn.closest("tr");
  try {
    const r = await fetch(url, { method: "DELETE" });
    if (r.ok) {
      row.remove();
    } else {
      alert("Delete failed: " + (await r.text()));
    }
  } catch (err) {
    alert("Delete failed: " + err);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("input.inline-edit").forEach((el) => {
    el.addEventListener("change", () => patchField(el));
    el.addEventListener("blur", () => patchField(el));
  });
  document.querySelectorAll("button.delete-row").forEach((btn) => {
    btn.addEventListener("click", () => deleteRow(btn));
  });
});
