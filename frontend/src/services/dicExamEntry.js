// Dedicated cross-origin exam-only exchange. Never use the logged-in API
// adapter here: Dawana's Camper Portal cookies must not accompany this request.
export const DIC_EXAM_ENTRY_URL = 'https://dawana-islamic-foundation-web-app-1.onrender.com/api/v1/dic/exam-only-entry/'
export const DIC_EXAM_MARKER = 'dicExamOnlyId'

export function dicExamId(value) {
  if (!/^[1-9][0-9]{0,15}$/.test(String(value ?? ''))) return null
  const exam = Number(value)
  return Number.isSafeInteger(exam) ? exam : null
}

export function dicExamPath(value) {
  const exam = dicExamId(value)
  return exam ? `/take-exam/dic?exam=${exam}` : null
}

export function validDicCredentials(camperId, hallCode) {
  return /^DIC-[0-9]{4}-[A-Z0-9]{10}$/.test(camperId) && /^[0-9]{5}$/.test(hallCode)
}

export async function requestDicExamTicket(fetcher, { exam, camperId, hallCode }, signal) {
  if (!dicExamId(exam) || !validDicCredentials(camperId, hallCode)) {
    throw Object.assign(new Error('Check the camper ID and hall code.'), { status: 400 })
  }
  const response = await fetcher(DIC_EXAM_ENTRY_URL, {
    method: 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error',
    referrerPolicy: 'no-referrer', mode: 'cors', signal,
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ exam, camper_id: camperId, hall_code: hallCode }),
  })
  if (!response.ok) throw Object.assign(new Error('Exam entry unsuccessful.'), { status: response.status })
  const data = await response.json()
  if (typeof data?.ticket !== 'string' || !/^[a-zA-Z0-9_-]{43}$/.test(data.ticket)) {
    throw new Error('Unexpected exam entry response.')
  }
  return data.ticket
}
