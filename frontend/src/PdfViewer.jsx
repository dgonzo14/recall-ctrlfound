import { useEffect, useRef, useState } from 'react'
import { GlobalWorkerOptions, TextLayer, getDocument } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { errorMessage } from './api.js'
import { findPassageSpan } from './highlight.js'

GlobalWorkerOptions.workerSrc = workerUrl

function isCancelled(err) {
  return err?.name === 'RenderingCancelledException' || err?.name === 'AbortException'
}

function PdfViewer({ target, onClose }) {
  const [pageOverride, setPageOverride] = useState(null)
  const [pageCount, setPageCount] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [highlightFound, setHighlightFound] = useState(false)

  const docCacheRef = useRef(new Map())
  const stageRef = useRef(null)
  const pageWrapRef = useRef(null)
  const canvasRef = useRef(null)
  const textLayerRef = useRef(null)
  const closeBtnRef = useRef(null)

  const pageNumber =
    pageOverride && pageOverride.passageId === target.passage_id
      ? pageOverride.page
      : target.page_number

  function goToPage(next) {
    setPageOverride({ passageId: target.passage_id, page: next })
  }

  // Focus the close button on open, lock body scroll, and close on Escape.
  // On close, return focus to whatever opened the viewer.
  useEffect(() => {
    const opener = document.activeElement
    closeBtnRef.current?.focus()
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    function handleKeyDown(event) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      document.body.style.overflow = previousOverflow
      window.removeEventListener('keydown', handleKeyDown)
      opener?.focus?.()
    }
  }, [onClose])

  // Release cached PDF documents when the viewer unmounts.
  useEffect(() => {
    const cache = docCacheRef.current
    return () => {
      for (const promise of cache.values()) {
        promise.then((doc) => doc.destroy()).catch(() => {})
      }
      cache.clear()
    }
  }, [])

  // Load (once per document while open), render page + text layer, and highlight passage.
  useEffect(() => {
    let active = true
    let renderTask = null
    let textLayer = null

    async function loadPdf(documentId) {
      const cache = docCacheRef.current
      if (!cache.has(documentId)) {
        const promise = fetch(`/api/documents/${documentId}/file`)
          .then(async (res) => {
            if (!res.ok) {
              const data = await res.json().catch(() => ({}))
              throw new Error(errorMessage(data, 'Could not load this PDF.'))
            }
            const buffer = await res.arrayBuffer()
            return getDocument({ data: new Uint8Array(buffer) }).promise
          })
          .catch((err) => {
            cache.delete(documentId)
            throw err
          })
        cache.set(documentId, promise)
      }
      return cache.get(documentId)
    }

    async function renderPage() {
      setLoading(true)
      setError('')
      setHighlightFound(false)

      try {
        const pdf = await loadPdf(target.document_id)
        if (!active) return
        setPageCount(pdf.numPages)

        const safePage = Math.min(Math.max(1, pageNumber), pdf.numPages)
        const page = await pdf.getPage(safePage)
        if (!active) return

        const availableWidth = Math.max(320, (stageRef.current?.clientWidth ?? 720) - 64)
        const baseViewport = page.getViewport({ scale: 1 })
        const scale = Math.min(1.65, Math.max(0.85, availableWidth / baseViewport.width))
        const viewport = page.getViewport({ scale })
        const cssWidth = Math.floor(viewport.width)
        const cssHeight = Math.floor(viewport.height)
        const dpr = window.devicePixelRatio || 1

        const wrap = pageWrapRef.current
        const canvas = canvasRef.current
        const textContainer = textLayerRef.current
        if (!wrap || !canvas || !textContainer) {
          setLoading(false)
          return
        }

        wrap.style.setProperty('--total-scale-factor', String(scale))
        wrap.style.setProperty('--scale-round-x', '1px')
        wrap.style.setProperty('--scale-round-y', '1px')
        wrap.style.width = `${cssWidth}px`
        wrap.style.height = `${cssHeight}px`

        canvas.width = Math.floor(cssWidth * dpr)
        canvas.height = Math.floor(cssHeight * dpr)
        canvas.style.width = `${cssWidth}px`
        canvas.style.height = `${cssHeight}px`

        const ctx = canvas.getContext('2d')
        renderTask = page.render({
          canvasContext: ctx,
          viewport,
          transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
        })

        const [textContent] = await Promise.all([page.getTextContent(), renderTask.promise])
        if (!active) return

        textContainer.replaceChildren()
        textLayer = new TextLayer({
          textContentSource: textContent,
          container: textContainer,
          viewport,
        })
        await textLayer.render()
        if (!active) return

        let firstHighlight = null
        if (safePage === target.page_number) {
          try {
            const span = findPassageSpan(textLayer.textContentItemsStr, target.text)
            if (span) {
              const divs = textLayer.textDivs
              const strs = textLayer.textContentItemsStr
              for (let i = span.start; i <= span.end && i < divs.length; i++) {
                if (!(strs[i] ?? '').trim()) continue
                divs[i].classList.add('pdf-highlight')
                if (!firstHighlight) firstHighlight = divs[i]
              }
            }
          } catch {
            firstHighlight = null
          }
        }

        setHighlightFound(Boolean(firstHighlight))
        setLoading(false)

        if (firstHighlight) {
          const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
          firstHighlight.scrollIntoView({
            behavior: reduced ? 'auto' : 'smooth',
            block: 'center',
          })
        } else {
          stageRef.current?.scrollTo({ top: 0 })
        }
      } catch (err) {
        if (!active || isCancelled(err)) return
        setError(err.message || 'Could not display this PDF page.')
        setLoading(false)
      }
    }

    renderPage()
    return () => {
      active = false
      renderTask?.cancel()
      textLayer?.cancel()
    }
  }, [target.document_id, target.page_number, target.text, pageNumber])

  const onMatchedPage = pageNumber === target.page_number

  return (
    <div
      className="viewer-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <section
        className="viewer-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`${target.filename}, page ${pageNumber}`}
      >
        <header className="viewer-bar">
          <div className="viewer-title-wrap">
            <strong className="viewer-filename" title={target.filename}>
              {target.filename}
            </strong>
            <span className="viewer-page-info">
              <span>
                Page {pageNumber}
                {pageCount ? ` of ${pageCount}` : ''}
              </span>
              {!loading && !error && onMatchedPage && highlightFound && (
                <span className="viewer-match-tag">Passage highlighted</span>
              )}
            </span>
          </div>

          <div className="viewer-controls">
            {!onMatchedPage && (
              <button
                type="button"
                className="viewer-btn"
                onClick={() => goToPage(target.page_number)}
              >
                Back to p. {target.page_number}
              </button>
            )}
            <button
              type="button"
              className="viewer-btn"
              onClick={() => goToPage(pageNumber - 1)}
              disabled={loading || pageNumber <= 1}
            >
              Previous
            </button>
            <button
              type="button"
              className="viewer-btn"
              onClick={() => goToPage(pageNumber + 1)}
              disabled={loading || !pageCount || pageNumber >= pageCount}
            >
              Next
            </button>
            <button
              ref={closeBtnRef}
              type="button"
              className="viewer-btn viewer-close"
              onClick={onClose}
              title="Close (Esc)"
            >
              Close
            </button>
          </div>
        </header>

        <div className="viewer-stage" ref={stageRef}>
          {error && (
            <p className="feedback is-error viewer-message" role="alert">
              {error}
            </p>
          )}
          {/* Stays mounted during errors so the canvas refs exist when the next page renders. */}
          <div
            className={`pdf-page-wrap${loading ? ' is-loading' : ''}`}
            ref={pageWrapRef}
            hidden={Boolean(error)}
          >
            <canvas ref={canvasRef} className="pdf-canvas" />
            <div ref={textLayerRef} className="textLayer pdf-text-layer" />
            {loading && (
              <div className="viewer-loading" role="status">
                Loading page…
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  )
}

export default PdfViewer
