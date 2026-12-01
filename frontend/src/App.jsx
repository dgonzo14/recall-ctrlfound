import { useEffect, useState } from 'react'
import DocumentsPanel from './DocumentsPanel.jsx'
import SearchPanel from './SearchPanel.jsx'
import StatusBadge from './StatusBadge.jsx'
import UploadPanel from './UploadPanel.jsx'

function App() {
  const [health, setHealth] = useState(null)
  const [library, setLibrary] = useState(null)
  // A counter we bump whenever the list might have changed.
  const [libraryVersion, setLibraryVersion] = useState(0)

  const ready = Boolean(health?.ready)

  // Health check every 5 seconds (same as before).
  useEffect(() => {
    function checkHealth() {
      fetch('/api/health')
        .then((response) => response.json())
        .then((data) => setHealth(data))
        .catch(() =>
          setHealth({ ready: false, phase: 'unreachable', detail: 'Could not reach the API.' }),
        )
    }

    checkHealth()
    const timer = setInterval(checkHealth, 5000)
    return () => clearInterval(timer)
  }, [])

  // Load the document list when Recall becomes ready, and again after each upload.
  useEffect(() => {
    if (!ready) return
    fetch('/api/documents')
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then((data) => setLibrary(data))
      .catch(() => {}) // if it fails, keep showing the last list we had
  }, [ready, libraryVersion])

  const documents = library?.documents ?? []

  return (
    <main>
      <header>
        <div>
          <h1>Recall</h1>
          <p className="tagline">Search your course notes by meaning.</p>
        </div>
        <StatusBadge health={health} />
      </header>

      {health && !health.ready && <p className="status-detail">{health.detail}</p>}

      <UploadPanel
        ready={Boolean(health?.ingestion_ready)}
        onUploaded={() => setLibraryVersion((version) => version + 1)}
      />
      <SearchPanel ready={ready} documents={documents} />
      <DocumentsPanel library={library} />
    </main>
  )
}

export default App