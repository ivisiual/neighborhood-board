import { createRequire } from 'node:module'

export const mini = createRequire(new URL('../../wechat-miniprogram/miniprogram/app.js', import.meta.url))
const definitions = new Map()
export function openPage(name, params = {}) {
  if (!definitions.has(name)) {
    global.Page = definition => definitions.set(name, definition)
    mini('./pages/' + name + '/index')
  }
  const definition = definitions.get(name)
  const page = {
    ...definition,
    data: structuredClone(definition.data),
    setData(patch) {
      for (const [key, value] of Object.entries(patch)) {
        const index = /^(\w+)\[(\d+)\]$/.exec(key)
        if (index) this.data[index[1]][Number(index[2])] = value
        else this.data[key] = value
      }
    },
  }
  page.onLoad?.(params)
  return page
}
