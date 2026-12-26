// In-memory, attempt-scoped question cache. Never persist examination content.
export function createQuestionCache(fetchQuestion) {
  const ready = new Map()
  const pending = new Map()
  let generation = 0
  return {
    peek: id => ready.get(id),
    clear() {
      generation++
      ready.clear()
      pending.clear()
    },
    get(id) {
      if (ready.has(id)) return Promise.resolve(ready.get(id))
      if (pending.has(id)) return pending.get(id)
      const epoch = generation
      const request = Promise.resolve().then(() => {
        if (epoch !== generation) throw new Error('Question cache invalidated')
        return fetchQuestion(id)
      }).then(payload => {
        if (epoch !== generation) throw new Error('Question cache invalidated')
        if (String(payload?.id) !== String(id)) throw new Error('Unexpected question response')
        ready.set(id, payload)
        return payload
      }).finally(() => {
        if (pending.get(id) === request) pending.delete(id)
      })
      pending.set(id, request)
      return request
    }
  }
}
