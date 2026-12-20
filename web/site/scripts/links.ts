// Fails the build on a broken link: a page, file or #anchor missing from dist/, or a link into
// the repo on GitHub whose file or heading is missing from this checkout.

import { existsSync, readdirSync, readFileSync, statSync } from "node:fs"
import { join, relative } from "node:path"
import { fileURLToPath } from "node:url"
import { REPO } from "../src/content.ts"

const dist = fileURLToPath(new URL("../dist/", import.meta.url))
const repo = fileURLToPath(new URL("../../../", import.meta.url))
const blob = `${REPO}/blob/main/`
const SITE = "https://felixhome.iliagrig.com"

const pages = readdirSync(dist, { recursive: true, encoding: "utf8" }).filter((path) =>
  path.endsWith(".html"),
)
const broken: string[] = []

for (const page of pages) {
  const html = readFileSync(join(dist, page), "utf8")
  const path = `/${page.replace(/index\.html$/, "")}`
  for (const [, link = ""] of html.matchAll(/\s(?:href|src|data-src)="([^"]+)"/g)) {
    const problem = check(link, path, html)
    if (problem) broken.push(`${path}: ${link}: ${problem}`)
  }
}

if (broken.length) {
  console.error(broken.join("\n"))
  process.exit(1)
}
console.log(`links: ${pages.length} pages, none broken`)

function check(link: string, page: string, html: string): string | undefined {
  if (link.startsWith(blob)) return inRepo(link.slice(blob.length))
  if (link === REPO) return
  if (link.startsWith(SITE)) return check(link.slice(SITE.length), page, html)
  if (/^[a-z]+:/.test(link)) return "an outside link: add it to scripts/links.ts once checked"
  const url = new URL(link, `https://site${page}`)
  const target = url.pathname.endsWith("/") ? `${url.pathname}index.html` : url.pathname
  const file = join(dist, decodeURIComponent(target))
  if (!existsSync(file)) return "no such file"
  const anchor = url.hash.slice(1)
  const at = target === `${page}index.html` ? html : readFileSync(file, "utf8")
  if (anchor && !at.includes(`id="${anchor}"`)) return "no such anchor"
}

function inRepo(path: string): string | undefined {
  const [file = "", anchor] = path.split("#")
  const full = join(repo, file)
  if (!existsSync(full) || !statSync(full).isFile()) return `no ${file} in the repo`
  if (!anchor) return
  const headings = readFileSync(full, "utf8").match(/^#+ .+$/gm) ?? []
  if (!headings.some((heading) => slug(heading) === anchor))
    return `no heading #${anchor} in ${relative(repo, full)}`
}

/** GitHub's anchor for a Markdown heading. */
function slug(heading: string): string {
  return heading
    .replace(/^#+ /, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N} _-]/gu, "")
    .replace(/ /g, "-")
}
