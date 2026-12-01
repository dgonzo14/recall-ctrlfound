const STARTING_PHASES = ['starting', 'waiting_for_qdrant', 'loading_model']

function StatusBadge({ health }) {
  let tone = 'checking'
  let label = 'Checking…'

  if (health) {
    if (health.ready) {
      tone = 'ready'
      label = 'Ready'
    } else if (STARTING_PHASES.includes(health.phase)) {
      tone = 'starting'
      label = 'Starting up…'
    } else {
      tone = 'down'
      label = 'Unavailable'
    }
  }

  return (
    <span className={`badge ${tone}`} title={health?.detail}>
      <span className="dot" aria-hidden="true" />
      {label}
    </span>
  )
}

export default StatusBadge