import { type FormEvent, Fragment, type ReactNode, useId, useState } from "react"
import { Cat } from "../cat/Cat"
import type { Flow } from "../hub/state"
import { duration, fill, t } from "../i18n"
import type {
  AdminRequest,
  SetupDone,
  SetupFailed,
  SetupField,
  SetupForm,
  SetupWait,
} from "../protocol/admin"
import { Dialog, webLink } from "../ui/Dialog"
import { Qr } from "../ui/Qr"

type Values = Record<string, string>

/** A plugin's flow, step by step, as `felix setup` walks it in the terminal. */
export function SetupDialog({
  flow,
  send,
  onAnswered,
  onClose,
  onRetry,
}: {
  flow: Flow
  send: (request: AdminRequest) => void
  onAnswered: () => void
  onClose: () => void
  onRetry: () => void
}) {
  const answer = (values: Values) => {
    send({ type: "setup_answer", flow: flow.id, values })
    onAnswered()
  }
  const cancel = () => {
    send({ type: "setup_cancel", flow: flow.id })
    onClose()
  }
  const step = flow.step
  const ended = step?.kind === "done" || step?.kind === "failed"
  return (
    <Dialog title={fill(t.settingUp, { plugin: flow.plugin })} onClose={ended ? onClose : cancel}>
      {step === null && <Waiting onCancel={cancel} />}
      {step?.kind === "form" && (
        <Form key={JSON.stringify(step)} form={step} onAnswer={answer} onCancel={cancel} />
      )}
      {step?.kind === "wait" && <Wait wait={step} onAnswer={answer} onCancel={cancel} />}
      {step?.kind === "done" && <Done done={step} onClose={onClose} />}
      {step?.kind === "failed" && <Failed failed={step} onClose={onClose} onRetry={onRetry} />}
    </Dialog>
  )
}

function Waiting({ onCancel }: { onCancel: () => void }) {
  return (
    <>
      <p className="waiting">
        <Cat mood="think" size={40} />
        {t.waiting}
      </p>
      <Actions onCancel={onCancel} />
    </>
  )
}

function Form({
  form,
  onAnswer,
  onCancel,
}: {
  form: SetupForm
  onAnswer: (values: Values) => void
  onCancel: () => void
}) {
  const link = webLink(form.link)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    onAnswer(Object.fromEntries(form.fields.map((f) => [f.name, String(data.get(f.name)).trim()])))
  }
  return (
    <form onSubmit={submit}>
      {form.text && <p>{form.text}</p>}
      {form.values.length > 0 && (
        <dl className="values">
          {form.values.map((value) => (
            <Fragment key={value.label}>
              <dt>{value.label}</dt>
              <dd>
                {value.value}
                <Copy text={value.value} />
              </dd>
            </Fragment>
          ))}
        </dl>
      )}
      {link && (
        <p>
          <a href={link} target="_blank" rel="noopener noreferrer">
            {link}
          </a>
        </p>
      )}
      {form.fields.map((field) => (
        <Field key={field.name} field={field} />
      ))}
      <Actions onCancel={onCancel}>
        <button type="submit">{t.next}</button>
      </Actions>
    </form>
  )
}

function Field({ field }: { field: SetupField }) {
  const id = useId()
  return (
    <div className="field">
      <label htmlFor={id}>{field.label}</label>
      {field.choices.length > 0 ? (
        <select id={id} name={field.name} required defaultValue="">
          <option value="" disabled>
            {t.choose}
          </option>
          {field.choices.map((choice) => (
            <option key={choice}>{choice}</option>
          ))}
        </select>
      ) : (
        <input
          id={id}
          name={field.name}
          type={field.secret ? "password" : "text"}
          required
          autoComplete="off"
          spellCheck={false}
        />
      )}
      {field.hint && <small className="muted">{field.hint}</small>}
    </div>
  )
}

function Wait({
  wait,
  onAnswer,
  onCancel,
}: {
  wait: SetupWait
  onAnswer: (values: Values) => void
  onCancel: () => void
}) {
  const link = webLink(wait.link)
  // In the step's language, English until plugins speak others: setup.md#decisions.
  const within = wait.within ? ` within ${duration(wait.within, "en")}` : ""
  return (
    <>
      <p>
        {wait.text}
        {within}
        {wait.qr || link ? ":" : "…"}
      </p>
      {wait.qr && <Qr text={wait.qr} label={wait.text} />}
      {link && (
        <p>
          <a className="button" href={link} target="_blank" rel="noopener noreferrer" title={link}>
            {wait.login ? t.logIn : t.open}
          </a>
        </p>
      )}
      {wait.login && <Paste onAnswer={onAnswer} />}
      <Actions onCancel={onCancel} />
    </>
  )
}

/** Copies `text`; the clipboard needs https or this machine, so plain http on a home network
 * shows none. */
function Copy({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  if (!navigator.clipboard) return null
  const copy = () =>
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    })
  return (
    <button type="button" className="ghost small" onClick={copy}>
      {copied ? t.copied : t.copy}
    </button>
  )
}

/** For a browser that can't reach the hub's callback: the person pastes where it ended. */
function Paste({ onAnswer }: { onAnswer: (values: Values) => void }) {
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const address = String(new FormData(event.currentTarget).get("address")).trim()
    if (address) onAnswer({ address })
  }
  return (
    <form className="paste" onSubmit={submit}>
      <label className="field">
        <small className="muted">{t.paste}</small>
        <input name="address" type="url" autoComplete="off" spellCheck={false} />
      </label>
      <button type="submit" className="ghost">
        {t.send}
      </button>
    </form>
  )
}

function Done({ done, onClose }: { done: SetupDone; onClose: () => void }) {
  return (
    <>
      <p className="waiting">
        <Cat mood="speak" size={40} />
        {done.text}
        {done.table.length > 0 ? ":" : "."}
      </p>
      {done.table.length > 0 && (
        <table>
          <tbody>
            {done.table.map((row) => (
              <tr key={row.join("\t")}>
                {row.map((cell, index) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: a row's cells never move
                  <td key={index}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="actions">
        <button type="button" onClick={onClose}>
          {t.done}
        </button>
      </div>
    </>
  )
}

function Failed({
  failed,
  onClose,
  onRetry,
}: {
  failed: SetupFailed
  onClose: () => void
  onRetry: () => void
}) {
  return (
    <>
      <p className="waiting error">
        <Cat mood="confused" size={40} />
        {failed.text}
      </p>
      <div className="actions">
        <button type="button" className="ghost" onClick={onClose}>
          {t.close}
        </button>
        <button type="button" onClick={onRetry}>
          {t.tryAgain}
        </button>
      </div>
    </>
  )
}

function Actions({ onCancel, children }: { onCancel: () => void; children?: ReactNode }) {
  return (
    <div className="actions">
      <button type="button" className="ghost" onClick={onCancel}>
        {t.cancel}
      </button>
      {children}
    </div>
  )
}
