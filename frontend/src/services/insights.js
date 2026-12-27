import { staffApiFetch } from './api.js'

export function insightPath(path, institutionId, query = {}) {
  const params = new URLSearchParams({ ...query, institution: String(institutionId) })
  return `intelligence/${path}?${params}`
}

// Every response names its workspace; a mismatch is never rendered.
export async function insightRequest(institutionId, path, options = {}, query = {}, request = staffApiFetch) {
  const data = await request(insightPath(path, institutionId, query), options)
  if (data?.institution !== institutionId) throw new Error('Workspace context changed.')
  return data
}

export const insightPost = (institutionId, path, body = {}, request) =>
  insightRequest(institutionId, path, { method: 'POST', body }, {}, request)

export function insightError(error) {
  const data = error?.data
  if (typeof data?.detail === 'string') return data.detail
  if (data && typeof data === 'object') {
    const first = Object.values(data).flat()[0]
    if (typeof first === 'string') return first
  }
  return 'The request could not be completed. Please try again.'
}
