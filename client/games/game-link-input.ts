import { ALL_DEEP_LINK_SCHEMES } from '../../common/deep-links'
import { gameFromPath } from '../../common/games/game-url'
import { parseReplayTimestamp, REPLAY_TIMESTAMP_PARAM } from '../../common/games/replay-timestamp'
import { ResultsSubPage } from '../../common/games/results-sub-page'
import { decodePrettyId, isPrettyId } from '../../common/pretty-id'
import { isShieldBatteryUrl } from '../navigation/external-link'

export interface GameLinkInput {
  gameId: string
  subPage?: ResultsSubPage
  timestampSeconds?: number
}

/** Parses a game link or the short ID from its URL without navigating to the pasted URL itself. */
export function parseGameLinkInput(input: string): GameLinkInput | undefined {
  const trimmed = input.trim()
  if (!trimmed) {
    return undefined
  }

  let url: URL
  try {
    url = new URL(trimmed)
  } catch {
    return isPrettyId(trimmed) ? { gameId: decodePrettyId(trimmed) } : undefined
  }

  let path: string
  if ((url.protocol === 'https:' || url.protocol === 'http:') && isShieldBatteryUrl(url)) {
    path = url.pathname
  } else if (ALL_DEEP_LINK_SCHEMES.includes(url.protocol.slice(0, -1))) {
    // In `shieldbattery://games/<id>`, the first path segment is parsed as the host.
    path = '/' + url.host + url.pathname
  } else {
    return undefined
  }

  const game = gameFromPath(path)
  if (!game) {
    return undefined
  }

  return {
    ...game,
    timestampSeconds: parseReplayTimestamp(url.searchParams.get(REPLAY_TIMESTAMP_PARAM)),
  }
}
