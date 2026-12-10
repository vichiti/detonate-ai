// PDF.js, set up once. Kept in its own file so tests can replace it.
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

/** Open a PDF from a File (it never leaves the browser). */
export async function openPdf(file) {
  const data = new Uint8Array(await file.arrayBuffer())
  return pdfjs.getDocument({ data }).promise
}

/** Draw one page (1-based) into a canvas, cssWidth pixels wide. Returns CSS pixels per PDF point. */
export async function drawPage(pdf, pageNumber, canvas, cssWidth) {
  const page = await pdf.getPage(pageNumber)
  const scale = cssWidth / page.getViewport({ scale: 1 }).width
  const sharp = window.devicePixelRatio || 1
  const viewport = page.getViewport({ scale: scale * sharp })
  canvas.width = viewport.width
  canvas.height = viewport.height
  canvas.style.width = `${cssWidth}px`
  canvas.style.height = `${viewport.height / sharp}px`
  await page.render({ canvas, viewport }).promise
  return scale
}
