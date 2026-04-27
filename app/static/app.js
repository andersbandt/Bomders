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

// Table sorting — click any <th data-sort> to sort its table.
// Cells can carry data-sort-val="..." for an explicit key; otherwise falls
// back to the first input's value, then textContent.
function cellSortKey(cell) {
  if (!cell) return "";
  if (cell.dataset.sortVal !== undefined) return cell.dataset.sortVal;
  const input = cell.querySelector("input[type='text'], input[type='number']");
  if (input) return input.value.trim();
  return cell.textContent.trim();
}

function sortTable(th) {
  const table = th.closest("table");
  const tbody = table.querySelector("tbody");
  const ths = Array.from(th.closest("tr").querySelectorAll("th"));
  const colIdx = ths.indexOf(th);

  const asc = th.dataset.sortDir !== "asc";
  ths.forEach((h) => { h.dataset.sortDir = ""; });
  th.dataset.sortDir = asc ? "asc" : "desc";

  Array.from(tbody.querySelectorAll("tr"))
    .sort((a, b) => {
      const av = cellSortKey(a.querySelectorAll("td")[colIdx]);
      const bv = cellSortKey(b.querySelectorAll("td")[colIdx]);
      const an = parseFloat(av), bn = parseFloat(bv);
      if (!isNaN(an) && !isNaN(bn)) return asc ? an - bn : bn - an;
      return asc ? av.localeCompare(bv) : bv.localeCompare(av);
    })
    .forEach((r) => tbody.appendChild(r));

  ths.forEach((h) => {
    const ind = h.querySelector(".sort-ind");
    if (ind) ind.textContent = h === th ? (asc ? " ▲" : " ▼") : "";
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

  // Sort headers.
  document.querySelectorAll("th[data-sort]").forEach((th) => {
    th.style.cursor = "pointer";
    th.style.userSelect = "none";
    th.addEventListener("click", () => sortTable(th));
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
