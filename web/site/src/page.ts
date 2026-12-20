// A command copies with one click; a language picked here is remembered by public/lang.js.

for (const button of document.querySelectorAll<HTMLButtonElement>("button[data-copy]")) {
  const label = button.textContent
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(button.dataset.copy ?? "")
      button.textContent = button.dataset.copied ?? label
      window.setTimeout(() => {
        button.textContent = label
      }, 1600)
    } catch {
      // No clipboard: the command stays on screen to select.
    }
  })
}

for (const link of document.querySelectorAll<HTMLAnchorElement>("a[data-lang]")) {
  link.addEventListener("click", () => {
    try {
      localStorage.setItem("lang", link.dataset.lang ?? "")
    } catch {
      // Storage off: the language just isn't remembered.
    }
  })
}
