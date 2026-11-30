import { useEffect, useState } from 'react'
import './ScanLoadingOverlay.css'

const DEFAULT_MESSAGES = [
  'Capturing the item',
  'Isolating the object',
  'Comparing with the reference',
  'Checking the weight',
  'Finalizing results',
]

// Full-screen loader shown while scan results are being computed.
// The messages rotate on a timer; they describe the pipeline, not live backend progress.
export default function ScanLoadingOverlay({ open, ...props }) {
  // Mounting fresh on every open resets the timer and message rotation.
  return open ? <LoaderBody {...props} /> : null
}

function LoaderBody({ title = 'Analyzing item', messages = DEFAULT_MESSAGES }) {
  const [tick, setTick] = useState(0)

  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), 2200)
    return () => clearInterval(timer)
  }, [])

  const index = Math.min(tick, messages.length - 1)

  return (
    <div className="scan-loader" role="alertdialog" aria-modal="true" aria-labelledby="scan-loader-title" aria-describedby="scan-loader-message">
      <div className="scan-loader-card">
        <div className="scan-loader-visual" aria-hidden="true">
          <span className="scan-loader-ring ring-outer" />
          <span className="scan-loader-ring ring-mid" />
        </div>

        <h2 id="scan-loader-title">{title}</h2>
        <p id="scan-loader-message" className="scan-loader-message" aria-live="polite">
          <span key={index}>{messages[index]}</span>
        </p>

        <div className="scan-loader-steps" aria-hidden="true">
          {messages.map((message, step) => (
            <span key={message} className={step < index ? 'done' : step === index ? 'active' : ''} />
          ))}
        </div>
      </div>
    </div>
  )
}
