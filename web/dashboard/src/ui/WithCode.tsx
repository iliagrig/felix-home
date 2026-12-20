/** `text` with its `{cmd}` shown as code. */
export function WithCode({ text, code }: { text: string; code: string }) {
  const [before, after] = text.split("{cmd}")
  return (
    <>
      {before}
      <code>{code}</code>
      {after}
    </>
  )
}
