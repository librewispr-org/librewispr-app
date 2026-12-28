// LibreWispr's pill in Claude Code, in the middle under the prompt. Written by `librewispr connect`, taken away by `librewispr disconnect`.
// LibreWispr keeps a small file with what it is doing and how loud it is. This reads that file and draws the pill.
// If "Find things in my chats with Claude Code" is switched on in LibreWispr, it also hands over what is said in this chat, and goes to a message when LibreWispr asks for it. That is at the end of this
// file. Otherwise it starts nothing and sends nothing.
const FILE = '@STATE@'
const [DARK, CREAM, GOLD] = [[22, 22, 20], [253, 252, 240], [255, 219, 128]]
const N = 9 // bars, as in the pill on the screen: low voices in the middle, consonants at the edges

let word = '' // ready, listening, tidying up, or nothing when it isn't running
let want = [] // how high each bar should be, 0 to 1. Nothing: it isn't hearing yet
let now = Array(N).fill(0) // and how high it is drawn
let open = 0 // 0: at rest, a thin line. 1: the whole pill
let seen = 0 // when the file last changed
let age = 0 // for how many looks it hasn't
let busy = false
let moving = null // the timer that is only there while something moves
let last = 0 // when the last picture was drawn
let site = '' // where it is drawn
let pictures = false // whether this terminal shows pictures. Ghostty and kitty do, and then it is the same pill, point for point

const active = () => word === 'listening' || word === 'tidying up'

async function look($) {
  if (busy) return
  busy = true
  const was = word
  try {
    const { mtimeMs } = await $.fs.stat(FILE)
    if (mtimeMs !== seen) {
      const [first, , third = '', fourth = ''] = (await $.fs.read(FILE)).split('\n')
      follows = fourth.startsWith('chats')
      if (fourth !== called) [called, hurry] = [fourth, follows] // somebody is asking about a chat just now
      if (!follows) forget()
      const said = first.replace(/^\d+ /, '')
      word = ['ready', 'listening', 'tidying up'].includes(said) ? said : ''
      const bars = [...third.trim()].map(c => ' ▁▂▃▄▅▆▇█'.indexOf(c) - 1)
      want = bars.length > N && bars.every(b => b >= 0) ? bars.slice((bars.length - N) / 2, (bars.length + N) / 2).map(b => b / 7) : []
      age = seen ? 0 : (Date.now() - mtimeMs) / 100
      seen = mtimeMs
    } else age += 1
    // LibreWispr touches the file every 30 seconds, and takes it away when it closes. An old one means that it crashed.
    if (age > 1000) word = ''
  } catch {
    word = ''
    seen = 0
    follows = false
  } finally {
    busy = false
  }
  if (active() && !moving) {
    last = Date.now()
    moving = $.clock.every(40, () => move($))
  }
  if (!was !== !word) $.ui.invalidate('ui.render')
  if (follows && word && (hurry || Date.now() > again)) follow($)
}

// One step of everything that moves, with the times of the pill on the screen.
async function move($) {
  const t = Date.now(), passed = Math.min(200, t - last)
  last = t
  const to = active() ? 1 : 0
  open += Math.max(-passed / 110, Math.min(passed / 110, to - open))
  now = now.map((v, i) => v + ((word === 'listening' ? want[i] ?? 0 : 0) - v) * (1 - Math.exp(-passed / 45)))
  if (!to && open === 0) {
    moving?.cancel()
    moving = null
    now.fill(0)
    $.ui.invalidate('ui.render')
  } else if (!pictures) {
    $.ui.invalidate('ui.render') // ten times a second at most
  } else if (site) {
    const { deny } = await $.ui.blit({ requestId: site, key: 'pill', source: picture() })
    if (deny) { // not here after all, such as inside tmux
      pictures = false
      $.ui.invalidate('ui.render')
    }
  }
}

const light = i => 0.34 + 0.66 * Math.max(0, Math.cos((Date.now() / 1100) * 2 * Math.PI - i * 0.4)) // it runs along the dots
const strength = i => (word === 'tidying up' ? light(i) : word === 'listening' && !want.length ? 0.34 : 1)

// --- as a picture: two points for each of the pill's, 77 by 30 of them, in a box of 7 characters in one row

const [WIDE, HIGH, COLUMNS] = [162, 60, 7]

function picture() {
  const out = new Uint8Array(WIDE * HIGH * 4)
  const ease = 1 - (1 - open) ** 3
  const [w, h] = [74 + 80 * ease, 16 + 44 * ease]
  const bars = ease < 0.5 ? [] : now.map((v, i) => [WIDE / 2 + (i - (N - 1) / 2) * 12, 6 + 30 * v, strength(i) * (ease * 2 - 1)])
  const ink = word === 'tidying up' ? GOLD : CREAM
  const edge = 0.47 - 0.23 * ease // its thin outline
  const far = (x, y, a, b, r) => { // how far a point is outside a rounded box in the middle
    const [p, q] = [Math.abs(x) - (a / 2 - r), Math.abs(y) - (b / 2 - r)]
    return Math.hypot(Math.max(p, 0), Math.max(q, 0)) + Math.min(Math.max(p, q), 0) - r
  }
  const cover = d => Math.max(0, Math.min(1, 0.5 - d))
  for (let y = 0; y < HIGH; y++) {
    for (let x = 0; x < WIDE; x++) {
      const d = far(x + 0.5 - WIDE / 2, y + 0.5 - HIGH / 2, w, h, h / 2)
      const solid = cover(d)
      if (!solid) continue
      const rim = (1 - cover(d + 2)) * edge
      let c = DARK.map((v, k) => v + (CREAM[k] - v) * rim)
      for (const [middle, tall, how] of bars) {
        if (Math.abs(x + 0.5 - middle) > 4) continue
        const on = cover(far(x + 0.5 - middle, y + 0.5 - HIGH / 2, 6, tall, 3)) * how
        c = c.map((v, k) => v + (ink[k] - v) * on)
      }
      const at = (y * WIDE + x) * 4
      out[at] = c[0]
      out[at + 1] = c[1]
      out[at + 2] = c[2]
      out[at + 3] = Math.round(255 * solid * (0.72 + 0.28 * ease))
    }
  }
  return { rgba: out.toBase64(), width: WIDE, height: HIGH }
}

// --- as text, where there are no pictures: as large as the pill, with two bars of dots in each character

const mix = (c, a) => '#' + c.map((v, i) => Math.round(v * a + DARK[i] * (1 - a)).toString(16).padStart(2, '0')).join('')

function letters() {
  if (open < 0.5) return [['  ━━━  ', '#787770']]
  const dots = [[[2], [16]], [[2, 4], [16, 32]], [[1, 2, 4], [8, 16, 32]], [[1, 2, 4, 64], [8, 16, 32, 128]]]
  const both = now.length % 2 ? [...now.slice(0, (N + 1) / 2), ...now.slice((N - 1) / 2)] : now // the middle one twice: ten bars in five characters
  const cells = []
  for (let i = 0; i < both.length; i += 2) {
    const bits = [0, 1].flatMap(side => dots[Math.min(3, Math.floor(both[i + side] * 3.99))][side])
    cells.push([String.fromCodePoint(0x2800 + bits.reduce((a, b) => a | b, 0)), mix(word === 'tidying up' ? GOLD : CREAM, strength(i)), mix(DARK, 1)])
  }
  return [['▐', mix(DARK, 1)], ...cells, ['▌', mix(DARK, 1)]]
}

// --- the chat, for whoever has switched that on ----------------------------------------------------------------

const PLACE = FILE.replace(/[^/]*$/, 'chat-') // where LibreWispr says which message to go to, and gets to know what came of it
const EVERY = 300000 // for so long what is new is collected here. Handing it over starts a program, and that costs more than all the rest
// What is still here when the session ends isn't lost: nobody asks about a closed chat, and when it's resumed, all of it is read again.
let follows = false
let session = ''
let newest = '' // the newest message that was read
let looked = 0 // when that was looked at
let again = 0 // and when to look again
let reading = false
let rows = [] // what LibreWispr doesn't have yet
let since = 0 // when the first of them was read
let handed = 0 // when it last got some
let called = '' // the number of the last question
let hurry = false
let used = '' // a place to go to counts once
let known = false // the command

function forget() {
  rows = []
  newest = ''
  looked = handed = 0
}

// What is new: the words of the user and of Claude. What a command printed comes in fields of its own, and nobody looks at those.
async function follow($) {
  if (reading) return
  reading = true
  const now = Date.now()
  const quick = hurry
  hurry = false
  again = now + 5000
  try {
    if (!known) {
      known = true
      await $.command.register({ name: 'there', description: 'Go to the message that LibreWispr has found' })
    }
    const id = await $.session.id()
    if (id !== session) {
      if (rows.length) await hand($) // of the chat before this one
      session = id
      forget()
    }
    const got = await $.session.messages(newest ? { after: newest } : { last: 4096 })
    if (!Array.isArray(got)) { // it has been shortened since. Next time from the start: what is known already doesn't count twice
      newest = ''
      again = 0
      return
    }
    const at = looked && now - looked < 20000 ? now : 0 // otherwise nobody knows when it was said
    if (!rows.length) since = now
    rows.push(...got.filter(m => typeof m?.uuid === 'string' && typeof m.text === 'string' && m.text.trim()).map(m => [m.uuid, m.role, m.text, at]))
    newest = got.at(-1)?.uuid ?? newest
    looked = now
    if (rows.length && (quick || !handed || rows.length > 200 || now - handed > EVERY)) await hand($)
    else if (!handed) handed = now // a new chat
  } catch {
    again = Date.now() + 60000 // LibreWispr has moved, or this version of Claude Code gives its messages in another way
    if (rows.length > 5000) forget()
  } finally {
    reading = false
  }
}

async function hand($) {
  while (rows.length) {
    let n = 0, size = 0
    while (n < rows.length && n < 200 && (!n || size < 500000)) size += rows[n++][2].length
    const { exitCode } = await $.process.run(['@LAUNCHER@', 'chat'], { stdin: JSON.stringify({ session, agent: 'claude', read: since, rows: rows.slice(0, n) }), timeoutMs: 120000 })
    if (exitCode) throw new Error('not taken')
    rows = rows.slice(n)
  }
  handed = Date.now()
}

// Go to the message that the user has just asked LibreWispr about. Only for this chat, only once, and only for a short time. Claude Code allows it in answer to a key or a command.
async function there($, how) {
  try {
    const to = JSON.parse(await $.fs.read(PLACE + 'target'))
    if (!follows || to.session !== session || to.n === used || !(Date.now() < to[how])) return null
    used = to.n
    const { deny = '' } = await $.ui.scroll({ to: { requestId: to.row }, block: 'start' })
    $.fs.write(PLACE + 'done', JSON.stringify({ n: to.n, deny })).catch(() => {})
    return { deny }
  } catch {
    return null
  }
}

export function register(on) {
  on('ui.key', { component: 'Prompt', key: 'f12' }, async ($, e, next) => (follows && e.ctrl && e.shift && (await there($, 'key')) ? {} : next(e)))
  on('command.run', { command: 'there' }, async $ => {
    const got = await there($, 'typed')
    if (!got) return { text: 'There is nothing to go to. Ask LibreWispr about this chat first.' }
    if (!got.deny) return {}
    return { text: got.deny.includes('scrollable') ? "Claude Code can only do that in its fullscreen mode, which you get with /tui fullscreen. LibreWispr's card shows what was said." : "That is no longer on this screen. LibreWispr's card shows what was said." }
  })
  on('session.start', async ($, e, next) => {
    try { pictures = ['ghostty', 'kitty'].includes(await $.env.get('TERM_PROGRAM')) || !!(await $.env.get('KITTY_WINDOW_ID')) } catch {}
    $.clock.every(100, () => look($))
    return next(e)
  })
  // The status line only takes text, the line below it takes pictures too.
  on('ui.render', { component: 'PromptHint' }, async ($, e, next) => {
    if (!word || !pictures || e.surface !== 'terminal') return next(e)
    const { Box, Image } = $.ui.resolve(e)
    site = e.requestId
    const left = Math.max(0, Math.round(((e.viewport?.columns ?? 80) - COLUMNS) / 2) - 2) // this line begins two characters in
    const pill = h(Image, { key: 'pill', source: picture(), columns: COLUMNS, rows: 1, alt: ' ' })
    return h(Box, { flexDirection: 'column' }, h(Box, { paddingLeft: left }, pill), h(Box, null, await next(e)))
  })
  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    if (!word || pictures) return next(e)
    const { Box, Text } = $.ui.resolve(e)
    const { columns, text } = e.props
    const drawn = letters()
    const pill = h(Text, null, ...drawn.map(([t, color, backgroundColor]) => h(Text, { color, backgroundColor }, t)))
    const left = Math.max(0, Math.round((columns - drawn.reduce((n, [t]) => n + t.length, 0)) / 2))
    const own = text ? await next(e) : null // the user's own status line: beside the pill if it is short enough, else above it
    const long = own ? Math.max(...text.split('\n').map(l => l.replace(/\x1b(\[[\d;:]*m|\]8;[^\x07\x1b]*(\x07|\x1b\\))/g, '').length)) : 0
    if (long > left - 2) return h(Box, { flexDirection: 'column' }, own, h(Box, { paddingLeft: left }, pill))
    return h(Box, { flexDirection: 'row' }, own, h(Box, { marginLeft: left - long, flexShrink: 0 }, pill)) // the engine's own node may not stand in a box with a width
  })
}
