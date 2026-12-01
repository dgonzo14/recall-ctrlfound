import { useRef, useState } from 'react'
import { errorMessage } from './api.js'

const MAX_BYTES = 25 * 1024 * 1024 // the backend's 25 MiB limit

// A pause button for async code: "wait this many milliseconds".
function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms))
}

// Kafka mode only: keep asking "is it done yet?" until the worker finishes.
async function waitUntilIndexed(documentId) {
    for (let attempt = 0; attempt < 300; attempt++) {
        await sleep(2000)
        const res = await fetch(`/api/documents/${documentId}`)
        const data = await res.json().catch(() => ({}))

        if (res.status === 404) throw new Error(errorMessage(data, 'Recall lost track of this upload. Try again.'))
        if (!res.ok) continue // API briefly unavailable; just ask again

        if (data.status === 'ready') return data.document
        if (data.status === 'failed') throw new Error(data.message || 'Indexing failed. Try uploading again.')
    }
    throw new Error('Indexing is taking longer than expected. Check the documents list later.')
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
    const [busy, setBusy] = useState(false)
    const [status, setStatus] = useState('')
    const [error, setError] = useState('')
    const inputRef = useRef(null) // a handle on the real file input, so we can clear it

    function handleFileChange(event) {
        const chosen = event.target.files[0] ?? null
        setStatus('')
        setError('')
        if (chosen && chosen.size > MAX_BYTES) {
            setError('That PDF is larger than the 25 MiB limit.')
            setFile(null)
            event.target.value = ''
            return
        }
        setFile(chosen)
    }

    async function handleSubmit(event) {
        event.preventDefault()
        if (!file) return
        setBusy(true)
        setError('')
        setStatus('Uploading and indexing… larger PDFs can take a minute.')

        try {
            const formData = new FormData()
            formData.append('file', file) // "file" is the field name the API expects

            // No Content-Type header here on purpose: the browser fills it in for FormData.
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
            inputRef.current.value = '' // clear the file picker
        } catch (err) {
            setStatus('')
            setError(err.message)
        } finally {
            setBusy(false)
        }
    }

    return (
        <section className="panel">
            <form onSubmit={handleSubmit}>
                <label htmlFor="pdf">Add a PDF of your notes</label>
                <div className="search-row">
                    <input
                        id="pdf"
                        ref={inputRef}
                        type="file"
                        accept="application/pdf,.pdf"
                        onChange={handleFileChange}
                        disabled={busy}
                    />
                    <button type="submit" disabled={!ready || busy || !file}>
                        {busy ? 'Working…' : 'Upload'}
                    </button>
                </div>
                <p className="hint">Text-based PDFs up to 25 MiB. Scanned images can’t be searched.</p>
            </form>

            {status && <p className="success" role="status">{status}</p>}
            {error && <p className="error" role="alert">{error}</p>}
        </section>
    )
}

export default UploadPanel