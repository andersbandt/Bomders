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

// Column visibility toggles — persisted in localStorage.
// Any <th class="col-FOO"> / <td class="col-FOO"> pair is toggled by
// a <button class="col-toggle" data-col="FOO"> button.
function applyCol(key, visible) {
  document.querySelectorAll(`.col-${key}`).forEach((el) => {
    el.style.display = visible ? "" : "none";
  });
  document.querySelectorAll(`.col-toggle[data-col="${key}"]`).forEach((btn) => {
    btn.classList.toggle("active", visible);
  });
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("input.inline-edit").forEach((el) => {
    el.addEventListener("change", () => patchField(el));
    el.addEventListener("blur", () => patchField(el));
  });
  document.querySelectorAll("button.delete-row").forEach((btn) => {
    btn.addEventListener("click", () => deleteRow(btn));
  });

  // Init column toggles from localStorage.
  const seen = new Set();
  document.querySelectorAll(".col-toggle").forEach((btn) => {
    const key = btn.dataset.col;
    if (!seen.has(key)) {
      seen.add(key);
      applyCol(key, localStorage.getItem(`col_${key}`) === "true");
    }
    btn.addEventListener("click", () => {
      const nowVisible = !btn.classList.contains("active");
      localStorage.setItem(`col_${key}`, nowVisible);
      applyCol(key, nowVisible);
    });
  });
});
