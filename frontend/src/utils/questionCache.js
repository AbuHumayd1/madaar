// In-memory, attempt-scoped question cache. Never persist examination content.
export function createQuestionCache(fetchQuestion) {
  const ready = new Map()
  const pending = new Map()
  return {
    peek: id => ready.get(id),
    get(id) {
      if (ready.has(id)) return Promise.resolve(ready.get(id))
      if (pending.has(id)) return pending.get(id)
      const request = Promise.resolve().then(() => fetchQuestion(id)).then(payload => {
        ready.set(id, payload)
        return payload
      }).finally(() => pending.delete(id))
      pending.set(id, request)
      return request
    },
  }
}
