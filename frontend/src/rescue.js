// What to do after sharing an OTP, paying, or installing an app a scammer asked for.
// The numbers and addresses are fixed official ones. Nothing from the checked message
// (or from any AI) is ever shown as a number to call.

export const RESCUE_STEPS = [
  { id: 'call_1930', phone: '1930' },
  { id: 'report_online', url: 'https://cybercrime.gov.in', site: 'cybercrime.gov.in' },
  { id: 'block_bank' },
  { id: 'change_pins' },
  { id: 'remove_apps' },
  { id: 'report_number', url: 'https://sancharsaathi.gov.in', site: 'sancharsaathi.gov.in' },
  { id: 'save_proof' },
]

/** Ticks for one check, remembered in this browser only. */
export function loadTicks(checkId) {
  try {
    return JSON.parse(localStorage.getItem(`rescue:${checkId}`)) || {}
  } catch {
    return {}
  }
}

export function saveTicks(checkId, ticks) {
  localStorage.setItem(`rescue:${checkId}`, JSON.stringify(ticks))
}
