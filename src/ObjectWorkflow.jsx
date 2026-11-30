import EnrollObject from './EnrollObject.jsx'
import './ObjectPages.css'

export default function ObjectWorkflow({ onInspectProduct }) {
  return (
    <main id="main" className="obj-page obj-workflow-page">
      <header className="obj-heading obj-workflow-heading">
        <div>
          <h1>Enroll a product</h1>
          <p>Photograph the genuine product and record its scale weight. Future inspections compare against these saved references.</p>
        </div>
      </header>
      <EnrollObject embedded onScanObject={onInspectProduct} />
    </main>
  )
}
