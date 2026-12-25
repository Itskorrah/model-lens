// Only collect small primitive values from own data properties. Never invoke getters.
import {appendFileSync} from 'node:fs'
import {types} from 'node:util'
let count = 0
globalThis.__modelLensObserve = function (key, value) {
  if (++count > 180) return
  const values = Object.create(null)
  let left = 180
  function walk(obj, path, depth) {
    if (--left < 0) return
    if (typeof obj === 'boolean' || (Number.isSafeInteger(obj) && Math.abs(obj) < 1e9)) {
      values[path] = obj
      return
    }
    if (!obj || typeof obj !== 'object' || depth > 4 || types.isProxy(obj)) return
    const list = Array.isArray(obj)
    if (!list && ![null, Object.prototype].includes(Object.getPrototypeOf(obj))) return
    if (list) values[path + '.length'] = obj.length
    for (const prop of Object.keys(obj).slice(0,list ? 4 : 40)) {
      if (left <= 0) break
      if (list ? !/^\d+$/.test(prop) : !/^[a-zA-Z][a-zA-Z0-9_]{0,38}$/.test(prop)) continue
      if (/password|token|secret|credential|key|nonce|timestamp|session|pin|phone|email/i.test(prop)) continue
      const desc = Object.getOwnPropertyDescriptor(obj, prop)
      if (desc && 'value' in desc) walk(desc.value, path + (list ? '[' + prop + ']' : '.' + prop),depth+1)
    }
  }
  walk(value,'',0)
  appendFileSync(process.env.LENS_VALUES, JSON.stringify({key,values}) + '\n')
}
