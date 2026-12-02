import { useRef, useState } from 'react'
import { errorMessage } from './api.js'

const MAX_BYTES = 25 * 1024 * 1024 // the backend's 25 MiB limit

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function formatSize(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

// Kafka mode only: keep asking "is it done yet?" until the worker finishes.
async function waitUntilIndexed(documentId) {
  for (let attempt = 0; attempt < 300; attempt++) {
    await sleep(2000)
    const res = await fetch(`/api/documents/${documentId}`)
    const data = await res.json().catch(() => ({}))

    if (res.status === 404) throw new Error(errorMessage(data, 'Recall lost track of this upload. Try again.'))
    if (!res.ok) continue

    if (data.status === 'ready') return data.document
    if (data.status === 'failed') throw new Error(data.message || 'Indexing failed. Try uploading again.')
  }
  throw new Error('Indexing is taking longer than expected. Check your documents list later.')
}

function describe(prefix, doc) {
  let text = `${prefix}: ${doc.filename} (${doc.page_count} pages, ${doc.passage_count} passages).`
  if (doc.skipped_pages.length > 0) {
    text += ` Pages with no readable text were skipped: ${doc.skipped_pages.join(', ')}.`
  }
  return text
}

function UploadPanel({ ready, onUploaded }) {
  const [file, setFile] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const inputRef = useRef(null)

  function pickFile(chosen) {
    setStatus('')
    setError('')
    if (chosen && chosen.size > MAX_BYTES) {
      setError('That PDF is larger than the 25 MiB limit.')
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
      return
    }
    setFile(chosen)
  }

  function handleDrop(event) {
    event.preventDefault()
    setDragging(false)
    if (busy) return
    const dropped = event.dataTransfer.files?.[0] ?? null
    if (!dropped) return
    if (!dropped.name.toLowerCase().endsWith('.pdf')) {
      setStatus('')
      setError('Choose a PDF file with a .pdf extension.')
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
      return
    }
    pickFile(dropped)
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (!file) return
    setBusy(true)
    setError('')
    setStatus('Uploading and indexing… larger PDFs can take a minute.')

    try {
      const formData = new FormData()
      formData.append('file', file)

      const res = await fetch('/api/documents', { method: 'POST', body: formData })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(errorMessage(data, 'Upload failed. Try again.'))

      if (res.status === 202) {
        setStatus('Queued. Waiting for the indexing worker…')
        const doc = await waitUntilIndexed(data.document_id)
        setStatus(describe('Ready', doc))
      } else {
        setStatus(describe(data.duplicate ? 'Already indexed' : 'Ready', data.document))
      }
      onUploaded()
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
    } catch (err) {
      setStatus('')
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="shelf-section">
      <h2>Add a PDF of your notes</h2>
      <form className="upload-form" onSubmit={handleSubmit}>
        <label
          htmlFor="pdf"
          className={`dropzone${dragging ? ' is-dragging' : ''}${file ? ' has-file' : ''}`}
          onDragOver={(event) => { event.preventDefault(); if (!busy) setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
        >
          <input
            id="pdf"
            ref={inputRef}
            className="sr-only"
            type="file"
            accept="application/pdf,.pdf"
            onChange={(event) => pickFile(event.target.files[0] ?? null)}
            disabled={busy}
          />
          <span className="dropzone-title">{file ? file.name : 'Drop a PDF here or browse'}</span>
          <span className="dropzone-sub">
            {file ? `${formatSize(file.size)}, click to change` : 'Text-based PDFs up to 25 MiB'}
          </span>
        </label>

        <button type="submit" className="btn-primary upload-btn" disabled={!ready || busy || !file}>
          {busy ? 'Uploading…' : 'Upload PDF'}
        </button>
        <p className="shelf-hint">Scanned image PDFs can’t be searched.</p>
      </form>

      {status && <p className="feedback is-ok" role="status">{status}</p>}
      {error && <p className="feedback is-error" role="alert">{error}</p>}
    </section>
  )
}

export default UploadPanel
