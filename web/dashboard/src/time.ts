/** A moment in the browser's zone: the time if today, else the day too. */
export function when(iso: string, language: string, now = new Date(), timeZone?: string): string {
  const date = new Date(iso)
  const day = (d: Date) => d.toLocaleDateString("en", { timeZone })
  const options: Intl.DateTimeFormatOptions = { hour: "numeric", minute: "2-digit", timeZone }
  if (day(date) !== day(now)) Object.assign(options, { day: "numeric", month: "short" })
  return new Intl.DateTimeFormat(language, options).format(date)
}
