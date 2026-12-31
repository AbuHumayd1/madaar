import { useEffect, useRef, useState } from 'react'
import './paper-wizard.css'

function localTime(value) {
  const date = new Date(value)
  return new Date(+date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

function encoded(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Unable to read this file.'))
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.readAsDataURL(file)
  })
}

const valid = q => q.text.trim() && q.options.length >= 2 && q.options.length <= 5 &&
  q.options.every(o => o.trim()) && new Set(q.options.map(o => o.trim().toLowerCase())).size === q.options.length &&
  q.answers.length && q.answers.every(i => i >= 0 && i < q.options.length)

function Question({ item, change, remove, index }) {
  function option(i, text) {
    change({ options: item.options.map((o, j) => i === j ? text : o) })
  }
  function drop(i) {
    change({ options: item.options.filter((_, j) => j !== i), answers: item.answers.filter(j => j !== i).map(j => j > i ? j-1 : j) })
  }
  return <div className="pw-item">
    <strong>{index + 1} · {item.file} · Q{item.number}</strong>
    {!!item.notes.length && <small>Import notes · {item.notes.join(' · ')}</small>}
    <textarea aria-label={'Question ' + (index + 1)} dir="auto" value={item.text} onChange={e => change({ text: e.target.value })}/>
    {item.options.map((o, i) => <div className="pw-option" key={i}>
      <label><input type="checkbox" checked={item.answers.includes(i)} onChange={e => change({
        answers: e.target.checked ? [...item.answers, i] : item.answers.filter(j => j !== i)
      })}/>{'ABCDE'[i]}</label>
      <input dir="auto" aria-label={'Option ' + (i + 1)} value={o} onChange={e => option(i, e.target.value)}/>
      <button type="button" aria-label={'Remove option ' + (i + 1)} onClick={() => drop(i)}>×</button>
    </div>)}
    <div className="pw-actions">
      {item.options.length < 5 && <button type="button" onClick={() => change({ options: [...item.options, ''] })}>+ Option</button>}
      <button type="button" onClick={remove}>Remove question</button>
      {!valid(item) && <strong>Check the question, options and answer.</strong>}
    </div>
  </div>
}

export default function PaperWizard({ send, groups, onPublished }) {
  const [step, go] = useState(0)
  const [group, select] = useState('')
  const [rows, setRows] = useState([])
  const [title, setTitle] = useState('')
  const [minutes, duration] = useState(60)
  const [starts, setStart] = useState(() => localTime(Date.now()))
  const [ends, setEnd] = useState(() => localTime(Date.now()+86400000))
  const [release, setRelease] = useState('manual')
  const [names, setNames] = useState('')
  const [busy, wait] = useState('')
  const [error, warn] = useState('')
  const [reviewed, confirm] = useState(false)
  const [receipt, done] = useState(null)
  const [notes, setNotes] = useState([])
  const [requestId] = useState(() => crypto.randomUUID())
  const pending = useRef(null)
  const top = useRef(null)
  useEffect(() => () => pending.current?.abort(), [])
  const selected = groups?.find(g => String(g.id) === group)
  const missing = rows.filter(q => !valid(q)).length
  const candidates = groups ? [] : names.split(/\r?\n/).map(v => v.trim()).filter(Boolean)
  const ready = rows.length > 0 && rows.length <= 200 && !missing && (!groups || selected)
  function stepTo(n) {
    warn(''); go(n); top.current?.scrollIntoView({ block: 'start' })
  }
  async function upload(files) {
    if (pending.current || !files.length) return
    const controller = new AbortController()
    pending.current = controller
    warn(''); confirm(false)
    let filename = ''
    try {
      const next = [], warnings = []
      for (const file of files) {
        filename = file.name
        wait('Reading ' + filename + '…')
        if (file.size > 1572864 || !/\.(docx|pdf)$/i.test(filename)) throw new Error('Choose a DOCX or PDF up to 1.5 MB.')
        const content = await encoded(file)
        controller.signal.throwIfAborted()
        const data = await send({ action: 'preview', format: filename.split('.').pop().toLowerCase(), content }, controller.signal)
        controller.signal.throwIfAborted()
        next.push(...data.questions.map(q => ({ ...q, file: filename })))
        warnings.push(...data.warnings)
      }
      if (!title.trim()) setTitle(selected ? selected.year + ' · ' + selected.name + ' exam' : files[0].name.replace(/\.[^.]+$/, '').slice(0, 190))
      setNotes([...new Set([...notes, ...warnings])])
      setRows([...rows, ...next])
      stepTo(1)
    } catch (e) {
      if (!controller.signal.aborted) warn(filename + ' · ' + (e.message || 'Unable to read this paper.') + ' This batch was not added.')
    } finally { pending.current = null; wait('') }
  }
  async function publish(event) {
    event.preventDefault()
    if (pending.current || !reviewed || !ready || step !== 2) return
    if (+new Date(ends) <= Math.max(+new Date(starts), Date.now())) return warn('Choose a later closing time.')
    const controller = new AbortController()
    pending.current = controller
    wait('Publishing…'); warn('')
    try {
      const response = await send({ action: 'publish', request_id: requestId, title, minutes: Number(minutes),
        starts: new Date(starts).toISOString(), ends: new Date(ends).toISOString(), release, candidates,
        reviewed, questions: rows.map(({text, options, answers}) => ({text, options, answers})),
        ...(groups ? { group: Number(group) } : {}) }, controller.signal)
      if (!controller.signal.aborted) {
        done(response); onPublished?.(response); setRows([]); setNames('')
      }
    } catch (e) {
      if (!controller.signal.aborted) warn((e.message || 'Could not confirm publication.') + ' Check the exam list before retrying here.')
    } finally { pending.current = null; wait('') }
  }
  if (receipt) return <section className="pw">
    <h2>{receipt.title}</h2>
    <p role="status">{receipt.count} questions · {groups ? 'Registration open. Campers can register in their portal. Verify each device in the hall.' : 'Published'}</p>
    {!groups && <>
      <p>Exam code <strong>{receipt.code}</strong> · <a href={'/take-exam#exam=' + receipt.code}>{window.location.origin}/take-exam#exam={receipt.code}</a></p>
      <p>{receipt.tickets.length ? 'Copy each private ID and PIN now. Send each candidate only their own details.' : 'Already published. Reset lost PINs in Access.'}</p>
      {receipt.tickets.map(row => <p key={row.id}>{row.name} · <bdi>{row.id}</bdi> · <code>{row.pin}</code></p>)}
      <a href={'/app/exams/' + receipt.exam}>Manage exam</a>
    </>}
  </section>
  return <section className="pw" ref={top}>
    <div className="pw-steps">{['Upload','Review','Publish'].map((s,i) => <strong key={s} aria-current={step === i ? 'step' : undefined}>{i+1} · {s}</strong>)}</div>
    <fieldset disabled={!!busy}>
      {step === 0 && <>
        {groups && <label>Camp class<select value={group} onChange={e => { select(e.target.value); setTitle(''); confirm(false) }}>
          <option value="">Choose class</option>
          {groups.map(g => <option key={g.id} value={g.id}>{g.year} · {g.name}</option>)}
        </select></label>}
        <label className="pw-drop">Choose one or more papers
          <input type="file" multiple disabled={groups && !selected} accept=".docx,.pdf" onChange={e => { upload(Array.from(e.target.files)); e.target.value = '' }}/>
          <small>Word (.docx) or text PDF · 1.5 MB each · up to 200 questions combined</small>
        </label>
        <p>Number each question and label options A–E. Put “Answer: B” below the options or include a numbered answer key. Scans and diagrams require separate preparation.</p>
        {!!rows.length && <button type="button" onClick={() => stepTo(1)}>Review {rows.length} questions</button>}
      </>}
      {step === 1 && <>
        <h3>{rows.length} questions · {missing} incomplete</h3>
        <p>Tick every correct option. Multiple ticks create a multiple-select question. Each question is worth one mark.</p>
        {notes.map(note => <strong key={note}>{note}</strong>)}
        {rows.length > 200 && <p role="alert">Reduce this paper to 200 questions.</p>}
        {rows.map((item,i) => <Question key={i} index={i} item={item}
          change={patch => { confirm(false); setRows(rows.map((q, j) => j === i ? {...q, ...patch} : q)) }}
          remove={() => { confirm(false); setRows(rows.filter((_,j) => i !== j)) }}/>)}
        <div className="pw-actions">
          <button type="button" onClick={() => stepTo(0)}>Add papers</button>
          <button type="button" onClick={() => { confirm(false); setRows([...rows, { text:'', file:'Manual', number:rows.length+1, options:['',''], answers:[], notes:[] }]) }}>Add question</button>
          <button className="pw-next" type="button" disabled={!ready} onClick={() => stepTo(2)}>Exam settings →</button>
        </div>
      </>}
      {step === 2 && <form onSubmit={publish}>
        <strong>{selected && selected.name + ' · '}{rows.length} questions · {rows.length} marks</strong>
        <label>Exam title<input required maxLength={190} value={title} onChange={e => { confirm(false); setTitle(e.target.value) }}/></label>
        <div className="pw-grid">
          <label>Duration in minutes<input required type="number" min="1" max="1440" value={minutes} onChange={e => { confirm(false); duration(e.target.value) }}/></label>
          <label>Release results<select value={release} onChange={e => { confirm(false); setRelease(e.target.value) }}>
            <option value="manual">After approval in Madaar</option>
            <option value="immediate">After automatic marking</option>
          </select></label>
          <label>Opens<input required type="datetime-local" value={starts} onChange={e => { confirm(false); setStart(e.target.value) }}/></label>
          <label>Closes<input required type="datetime-local" value={ends} onChange={e => { confirm(false); setEnd(e.target.value) }}/></label>
        </div>
        <small>Times use {Intl.DateTimeFormat().resolvedOptions().timeZone}. The closing time limits every attempt.</small>
        {groups ? <p>Registration opens on publication and closes once the first attempt starts. Hall verification is required.</p> :
          <label>Candidates · one per line<textarea required rows={5} value={names} onChange={e => { confirm(false); setNames(e.target.value) }} placeholder={'Aisha Yusuf\n@EXISTING-ID'}/>
          <small>Enter names to create candidates or prefix existing IDs with @. Up to 100. Keep individual PINs private.</small></label>}
        <label className="pw-confirm"><input type="checkbox" checked={reviewed} onChange={e => confirm(e.target.checked)}/>I checked the paper, answer key and exam settings.</label>
        <div className="pw-actions"><button type="button" onClick={() => { confirm(false); stepTo(1) }}>Back to questions</button>
          <button className="pw-next" disabled={!reviewed || (!groups && (!candidates.length || candidates.length > 100))}>Publish exam</button></div>
      </form>}
    </fieldset>
    {busy && <p role="status">{busy}</p>}
    {error && <p role="alert">{error}</p>}
  </section>
}
