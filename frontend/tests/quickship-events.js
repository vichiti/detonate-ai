// The events the server sent for the QuickShip SMS (recorded from a live run, screenshot trimmed).
const LINK = 'http://quickshlp-courier.test:8090'

export const VERDICT = {
  id: 'job1', kind: 'sms_text', level: 'danger', colour: 'red',
  headline_en: "Don't open this link. It asks for your card details and OTP.",
  headline_hi: 'इस लिंक को न खोलें। यह आपके कार्ड की जानकारी और OTP माँगता है।',
  reasons: [
    { code: 'link.card_and_otp_together', level: 'danger', detail: 'The page asks for card details and an OTP together.', source: 'rule', item: 'link 1' },
    { code: 'domain.look_alike', level: 'danger', detail: 'quickshlp-courier.test looks like QuickShip Courier.', source: 'rule', item: 'link 1' },
    { code: 'text.urgent_pressure', level: 'caution', detail: 'The message rushes you: on hold, pay now.', source: 'rule', item: 'message' },
    { code: 'ai.classifier_concern', level: 'danger', detail: 'Courier name spelled wrong in the link', source: 'ai', item: 'classifier' },
  ],
  evidence: [
    { type: 'hop', index: 0, url: `${LINK}/s/qs4821`, arrived_by: 'initial', status: 302, screenshot: null, item: 'link 1' },
    { type: 'hop', index: 2, url: `${LINK}/verify?id=QS4821`, arrived_by: 'js', status: 200, screenshot: 'AAAA', item: 'link 1' },
  ],
  ai_level: 'danger', rule_override: false, ai_ignored: false,
  items: [{ name: 'message', kind: 'text', url: null, level: 'caution' }, { name: 'link 1', kind: 'link', url: `${LINK}/s/qs4821`, level: 'danger' }],
}

export const EVENTS = [
  ['step', { helper: 'classifier', status: 'working' }],
  ['step', { helper: 'classifier', status: 'done', kind: 'sms_text', links: [`${LINK}/s/qs4821`] }],
  ['step', { helper: 'link', item: 'link 1', status: 'working', url: `${LINK}/s/qs4821` }],
  ['hop', { item: 'link 1', index: 0, url: `${LINK}/s/qs4821`, arrived_by: 'initial' }],
  ['hop', { item: 'link 1', index: 1, url: `${LINK}/track?id=QS4821`, arrived_by: 'http' }],
  ['hop', { item: 'link 1', index: 2, url: `${LINK}/verify?id=QS4821`, arrived_by: 'js' }],
  ['step', { helper: 'link', item: 'link 1', status: 'done', level: 'danger' }],
  ['step', { helper: 'guardian', status: 'working' }],
  ['step', { helper: 'guardian', status: 'done', level: 'danger' }],
  ['verdict', VERDICT],
]
