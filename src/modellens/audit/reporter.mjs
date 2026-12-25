// Node's test reporter receives typed events, independent of application stdout.
import {relative, sep} from 'node:path'
import {writeFileSync} from 'node:fs'
import {pathToFileURL} from 'node:url'

const local = file => relative(process.cwd(), file).split(sep).join('/')
function assertionLine(data) {
  const error = data.details?.error
  if (error?.failureType !== 'testCodeFailure' || error.cause?.code !== 'ERR_ASSERTION') return null
  const first = String(error.cause.stack).split('\n').find(s => /^\s+at /.test(s))
  if (!first) return null
  for (const prefix of [pathToFileURL(data.file).href, data.file]) {
    const n = first.indexOf(prefix + ':')
    if (n < 0) continue
    return Number(first.slice(n + prefix.length + 1).split(':')[0]) || null
  }
  return null
}

export default async function* reporter(events) {
  const rows = []
  const hit = Object.create(null)
  let summary = null
  let coverage = false
  const files = JSON.parse(process.env.LENS_TARGETS)
  for await (const {type, data} of events) {
    if (type === 'test:summary' && !data.file) summary = data.counts
    if (type === 'test:coverage') {
      coverage = true
      for (const file of data.summary.files) {
        const path = local(file.path)
        if (files.includes(path)) hit[path] = file.lines.filter(l => l.count > 0).map(l => l.line)
      }
    }
    if (type !== 'test:pass' && type !== 'test:fail') continue
    if (data.details?.type === 'suite') continue
    const file = data.file ? local(data.file) : ''
    const state = data.skip || data.todo ? 'skip' : type === 'test:pass' ? 'pass' : 'fail'
    rows.push({file, name: data.name, state, line: state === 'fail' && file ? assertionLine(data) : null,
      kind: data.details?.error?.cause?.code || data.details?.error?.failureType})
  }
  writeFileSync(process.env.LENS_RESULT, JSON.stringify({rows, hit, coverage, summary}))
  yield ''
}
