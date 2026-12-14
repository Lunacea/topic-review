(() => {
  const form = document.querySelector("#accuracy-form");
  const status = document.querySelector("#accuracy-save-status");
  const attribute = document.querySelector("#attribute-judgment");
  const correction = document.querySelector("#attribute-correction");
  const done = document.querySelector("#accuracy-done");
  const progress = document.querySelector(".accuracy progress");
  const reference = form.hasAttribute("data-reference");
  let pending = Promise.resolve(true);
  let revision = 0;
  let dirty = false;
  let navigating = false;

  function updateFields() {
    if (!attribute) return;
    attribute.hidden = form.elements.range.value === "not_mention";
    correction.hidden = attribute.hidden || form.elements.attribute.value !== "wrong";
    attribute.disabled = attribute.hidden;
    form.elements.correct.disabled = correction.hidden;
  }

  function save() {
    updateFields();
    dirty = true;
    if (reference) {
      status.textContent = "「保存して次へ」を押すと，変更を保存します．";
      return;
    }
    const current = ++revision;
    const data = new FormData(form);
    data.set("action", "autosave");
    status.textContent = "保存中…";
    pending = pending.then(async () => {
      if (current !== revision) return false;
      try {
        const response = await fetch(form.action, { method: "POST", body: data });
        if (!response.ok) throw new Error("save");
        const saved = await response.json();
        if (current === revision) {
          done.textContent = saved.done;
          progress.value = saved.done;
          status.textContent = "保存しました．";
          dirty = false;
        }
        return true;
      } catch {
        if (current === revision) status.textContent = "保存できませんでした．接続を確認してから，「次へ」を押して保存し直せます．";
        return false;
      }
    });
    return pending;
  }

  window.addEventListener("beforeunload", event => {
    if (!dirty || navigating) return;
    event.preventDefault();
    event.returnValue = "";
  });
  form.addEventListener("input", save);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (navigating) return;
    navigating = true;
    await pending;
    HTMLFormElement.prototype.submit.call(form);
  });
  document.querySelectorAll(".accuracy a[href]").forEach(link => {
    link.addEventListener("click", async event => {
      if (!dirty || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (await pending) location.assign(link.href);
    });
  });
  form.addEventListener("keydown", event => {
    if (event.altKey || event.ctrlKey || event.metaKey || !/^[1-4]$/.test(event.key)) return;
    const fieldset = event.target.closest("fieldset[data-choices]");
    if (!fieldset) return;
    const radio = fieldset.querySelectorAll("input[type=radio]")[Number(event.key) - 1];
    if (radio) {
      event.preventDefault();
      radio.focus();
      radio.click();
    }
  });
  updateFields();
  const first = form.querySelector("fieldset input:checked, fieldset input, #missed");
  first?.focus({ preventScroll: true });
})();
