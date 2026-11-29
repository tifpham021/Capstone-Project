import EnrollObject from './EnrollObject.jsx'
import './ObjectPages.css'

export default function ObjectWorkflow({ onInspectProduct }) {
  return (
    <main id="main" className="obj-page obj-workflow-page">
      <header className="obj-heading obj-workflow-heading">
        <div>
          <h1>Enroll a product</h1>
          <p>Add a genuine product’s reference images, expected weight, and identifying information.</p>
        </div>
      </header>
      <EnrollObject embedded onScanObject={onInspectProduct} />
    </main>
  )
}
