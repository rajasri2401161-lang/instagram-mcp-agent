import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
let token = sessionStorage.getItem('t')
async function api(path, method = 'GET', body) {
  const form = body instanceof FormData
  const r = await fetch('/api' + path, { method, headers: { Authorization: 'Bearer ' + token, ...(body && !form && { 'Content-Type': 'application/json' }) }, body: form ? body : body && JSON.stringify(body) })
  const d = await r.json().catch(() => ({}))
  if (r.status === 401 && path !== '/login') { sessionStorage.clear(); location.reload() }
  if (!r.ok) throw Error(typeof d.detail === 'string' ? d.detail : 'Request failed')
  return d
}
const TABS = ['Dashboard', 'Connect Instagram', 'Upload Video', 'AI Caption Generator', 'Scheduled Posts', 'Published Posts', 'Settings']
function App() {
  const [ready, setReady] = useState(!!token), [pw, setPw] = useState(''), [tab, setTab] = useState(TABS[0])
  const [data, setData] = useState({ posts: [] }), [id, setId] = useState(), [msg, setMsg] = useState(''), [busy, setBusy] = useState(false)
  const load = () => api('/state').then(setData).catch(e => setMsg(e.message))
  useEffect(() => { if (!ready) return; load(); const t = setInterval(load, 8000); return () => clearInterval(t) }, [ready])
  const run = async fn => { setBusy(true); setMsg(''); try { await fn(); await load() } catch (e) { setMsg(e.message) } setBusy(false) }
  if (!ready) return <form className="mx-auto mt-24 max-w-xs space-y-3" onSubmit={e => { e.preventDefault(); run(async () => { token = (await api('/login', 'POST', { password: pw })).token; sessionStorage.setItem('t', token); setReady(true) }) }}>
    <h1 className="text-2xl font-bold">Reel Agent</h1><input type="password" placeholder="App password (not Instagram)" value={pw} onChange={e => setPw(e.target.value)} /><button>Log in</button><p>{msg}</p></form>
  const { posts, account } = data
  const post = posts.find(p => p.id === id)
  const open = p => { setId(p.id); setTab('AI Caption Generator') }
  const upload = f => f && run(async () => { const b = new FormData(); b.append('file', f); setId((await api('/videos', 'POST', b)).id); setTab('AI Caption Generator') })
  const list = items => items.length ? items.map(p => <div key={p.id} className="flex flex-wrap items-center gap-3 border-b py-3">
    <div className="flex-1"><b>{p.filename}</b><div className="text-sm">{p.status}{p.scheduled_at && ', ' + new Date(p.scheduled_at).toLocaleString()}{p.media_id && ', media ID ' + p.media_id}</div>{p.error && <div className="text-sm text-red-700">{p.error}</div>}{p.status === 'unknown' && <div className="text-sm">Check Instagram before uploading this again.</div>}</div>
    <button onClick={() => open(p)}>Open</button><button onClick={() => confirm('Delete from this app? It stays on Instagram if published.') && run(() => api('/posts/' + p.id, 'DELETE'))}>Delete</button></div>) : <p className="py-3 text-slate-500">Nothing here yet.</p>
  const by = (...s) => posts.filter(p => s.includes(p.status))
  return <div className="mx-auto max-w-5xl p-4 md:flex gap-8">
    <nav className="flex flex-wrap gap-1 md:w-52 md:flex-col md:self-start">{TABS.map(t => <button key={t} className={t === tab ? '' : '!bg-transparent !text-slate-700 text-left'} onClick={() => setTab(t)}>{t}</button>)}</nav>
    <main className="flex-1 space-y-4"><h1 className="text-2xl font-bold">{tab}</h1>{msg && <p role="alert" className="text-red-700">{msg}</p>}{busy && <p>Working…</p>}
      {(tab === 'Dashboard' || tab === 'Connect Instagram') && (account ? <div className="flex items-center gap-3"><img src={account.picture} alt="" className="h-12 w-12 rounded-full" /><b>@{account.username}</b></div> : <p>Instagram is not connected.</p>)}
      {tab === 'Dashboard' && <><p>{by('published').length} published, {by('draft').length} drafts, {by('scheduled', 'publishing').length} queued, {by('failed', 'unknown').length} need attention</p>{list(posts.slice(0, 10))}</>}
      {tab === 'Connect Instagram' && <><button onClick={() => run(async () => { location.href = (await api('/instagram/connect')).url })}>{account ? 'Reconnect' : 'Connect with Instagram'}</button></>}
      {tab === 'Upload Video' && <label onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); upload(e.dataTransfer.files[0]) }} className="block rounded-lg border-2 border-dashed p-10 text-center">Drop an MP4 or MOV here, or choose one<input type="file" accept="video/mp4,video/quicktime" disabled={busy} onChange={e => upload(e.target.files[0])} /></label>}
      {tab === 'AI Caption Generator' && (post ? <Editor key={post.id} post={post} run={run} busy={busy} /> : <>{list(by('draft'))}</>)}
      {tab === 'Scheduled Posts' && list(by('scheduled', 'publishing', 'failed', 'unknown'))}
      {tab === 'Published Posts' && list(by('published'))}
      {tab === 'Settings' && <div className="space-x-2"><button disabled={!account} onClick={() => run(() => api('/instagram', 'DELETE'))}>Disconnect Instagram</button><button onClick={() => { sessionStorage.clear(); location.reload() }}>Log out</button></div>}
    </main></div>
}
function Editor({ post, run, busy }) {
  const [cap, setCap] = useState(post.caption), [feed, setFeed] = useState(post.share_to_feed), [when, setWhen] = useState('')
  const [tone, setTone] = useState('Aesthetic'), [ask, setAsk] = useState('Prepare this video for Instagram'), [ai, setAi] = useState()
  const locked = !['draft', 'scheduled', 'failed'].includes(post.status)
  const local = d => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
  const save = action => {
    const time = action === 'schedule' ? new Date(when) : null
    if (action === 'publish' && !confirm('Publish this Reel to Instagram now?\n\n' + cap)) return
    if (time && (isNaN(time) || !confirm('Schedule for ' + time.toLocaleString() + '?\n\n' + cap))) return
    run(() => api('/posts/' + post.id, 'PUT', { caption: cap, share_to_feed: feed, action, scheduled_at: time?.toISOString() }))
  }
  const generate = () => run(async () => {
    const r = await api(`/videos/${post.id}/ai`, 'POST', { instruction: ask, tone, caption: cap, now: new Date().toString() })
    setAi(r); if (r.schedule_at) setWhen(local(new Date(r.schedule_at)))
  })
  return <div className="space-y-3">
    <video src={post.url} controls className="max-h-96 rounded-lg bg-black" />
    <p className="text-sm">{post.filename}, {post.duration.toFixed(1)} s, {(post.size / 1048576).toFixed(1)} MB, status: {post.status}</p>
    <input aria-label="Instruction" value={ask} onChange={e => setAsk(e.target.value)} />
    <select aria-label="Tone" value={tone} onChange={e => setTone(e.target.value)}>{['Professional', 'Aesthetic', 'Funny', 'Motivational', 'Minimal', 'Trending'].map(t => <option key={t}>{t}</option>)}</select>
    <button disabled={busy} onClick={generate}>Ask the agent</button>
    {ai && <div className="space-y-2"><p>{ai.summary}</p>{['short', 'long'].map(k => <div key={k}><p>{ai[k]} {ai.hashtags}</p><button onClick={() => setCap(ai[k] + '\n\n' + ai.hashtags)}>Use {k} caption</button></div>)}</div>}
    <textarea aria-label="Caption" rows="6" maxLength="2200" placeholder="Caption and hashtags" value={cap} onChange={e => setCap(e.target.value)} />
    <label className="block"><input type="checkbox" checked={feed} onChange={e => setFeed(e.target.checked)} />Also share to feed</label>
    <input type="datetime-local" aria-label="Schedule time" value={when} onChange={e => setWhen(e.target.value)} />
    <div className="flex flex-wrap gap-2">{[['draft', 'Save draft / cancel schedule'], ['schedule', 'Schedule'], ['publish', 'Confirm Publish']].map(([a, l]) => <button key={a} disabled={busy || locked || (a === 'schedule' && !when)} onClick={() => save(a)}>{l}</button>)}</div>
  </div>
}
createRoot(document.getElementById('root')).render(<App />)
