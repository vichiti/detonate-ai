// Demo samples anyone can try with one tap. The files in public/samples/ are copies of
// demo-samples/ (made-up brands only), so they match the cached and recorded checks.
export const SAMPLES = [
  { id: 'sms', file: 'sms.txt', kind: 'text' },
  { id: 'clean', file: 'invoice_clean.pdf', kind: 'pdf' },
  { id: 'qr', file: 'invoice_qr_mismatch.pdf', kind: 'pdf' },
  { id: 'hidden', file: 'invoice_hidden_prompt.pdf', kind: 'pdf' },
  { id: 'rental', file: 'rental_agreement_unfair.pdf', kind: 'pdf' },
]

/** Loads a sample: { text } for the message, { file } for a PDF. Throws if it can't be fetched. */
export async function loadSample(sample) {
  const response = await fetch(`/samples/${sample.file}`)
  if (!response.ok) throw new Error(`sample ${sample.file}: ${response.status}`)
  if (sample.kind === 'text') return { text: (await response.text()).trim() }
  const bytes = await response.arrayBuffer()
  return { file: new File([bytes], sample.file, { type: 'application/pdf' }) }
}
