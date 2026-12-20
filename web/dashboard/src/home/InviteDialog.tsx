import { Cat } from "../cat/Cat"
import type { Invite } from "../hub/state"
import { duration, fill, t } from "../i18n"
import { Dialog } from "../ui/Dialog"
import { Qr } from "../ui/Qr"

/** A pairing code for another browser, as a QR for a phone; it closes on «paired». */
export function InviteDialog({
  invite,
  joined,
  onClose,
}: {
  invite: Invite | null
  joined: string | null
  onClose: () => void
}) {
  // The page's own address: behind a proxy or the cloud, the hub can't know it.
  const link = invite && `${location.origin}/#pair=${invite.code}`
  return (
    <Dialog title={t.addBrowser} onClose={onClose}>
      {joined || !invite || !link ? (
        <p className="joined">
          <Cat mood="speak" size={40} />
          {fill(t.joined, { name: joined ?? "" })}
        </p>
      ) : (
        <>
          <p>{fill(t.inviteHow, { within: duration(invite.within) })}</p>
          <Qr text={link} label={t.addBrowser} />
          <p className="link">
            <code>{link}</code>
          </p>
        </>
      )}
      <div className="actions">
        <button type="button" onClick={onClose}>
          {t.close}
        </button>
      </div>
    </Dialog>
  )
}
