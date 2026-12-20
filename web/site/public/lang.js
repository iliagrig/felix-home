// On /, before the page shows: a browser that prefers Russian goes to /ru/, unless a language was
// picked on the site. A script file, not inline: the CSP allows no inline script.
try {
  const picked = localStorage.getItem("lang")
  const preferred = navigator.languages.find((tag) => /^(en|ru)\b/i.test(tag))
  if ((picked || preferred?.slice(0, 2).toLowerCase()) === "ru")
    location.replace(`/ru/${location.hash}`)
} catch {
  // Storage off: stay in English.
}
