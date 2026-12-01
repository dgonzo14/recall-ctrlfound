// The API explains problems in a "detail" field. Sometimes it's a sentence,
// sometimes a list of problems. Turn either one into a readable message.
export function errorMessage(data, fallback) {
  if (typeof data?.detail === 'string') return data.detail
  if (Array.isArray(data?.detail)) return data.detail.map((item) => item.msg).join(' ')
  return fallback
}