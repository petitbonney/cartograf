import type { Cartography } from './types'

export class ParseError extends Error {}

/** Parse cartograf's JSON output into a Cartography object. */
export function parseCartography(text: string, name = 'file'): Cartography {
  const trimmed = text.trimStart()
  if (!trimmed) throw new ParseError(`${name} is empty`)
  if (trimmed.startsWith('<')) {
    throw new ParseError(`${name} looks like an HTML page, not a cartograf output file`)
  }
  if (!trimmed.startsWith('{')) {
    throw new ParseError(`${name} is not JSON. cartograf writes JSON only: re-run it to get a cartography.json`)
  }

  let data: unknown
  try {
    data = JSON.parse(text)
  } catch (err) {
    throw new ParseError(`${name} could not be parsed: ${(err as Error).message.split('\n')[0]}`)
  }

  if (!isObject(data) || !isObject(data.repos)) {
    throw new ParseError(`${name} is not a cartograf output file (no "repos" section)`)
  }
  return {
    meta: isObject(data.meta) ? data.meta : {},
    frameworks: isObject(data.frameworks) ? (data.frameworks as Cartography['frameworks']) : {},
    repos: data.repos as Cartography['repos'],
    review: Array.isArray(data.review) ? (data.review as Cartography['review']) : [],
  }
}

function isObject(v: unknown): v is Record<string, any> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}
