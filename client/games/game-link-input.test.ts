import { describe, expect, test, vi } from 'vitest'
import { ResultsSubPage } from '../../common/games/results-sub-page'
import { encodePrettyId } from '../../common/pretty-id'
import * as serverUrl from '../network/server-url'
import { parseGameLinkInput } from './game-link-input'

const GAME_ID = '5eed0000-0000-0000-0000-000000000042'
const PRETTY_ID = encodePrettyId(GAME_ID)
const GAME_URL = `https://shieldbattery.net/games/${PRETTY_ID}`

describe('client/games/game-link-input', () => {
  test.each([PRETTY_ID, `  ${PRETTY_ID}  `, GAME_URL, ` ${GAME_URL}/ `])(
    'decodes the game ID in %s',
    input => {
      expect(parseGameLinkInput(input)).toEqual({ gameId: GAME_ID })
    },
  )

  test('accepts HTTP only for a configured HTTP server origin', () => {
    using origin = vi.spyOn(serverUrl, 'getServerOrigin')
    origin.mockReturnValue('http://localhost:5555')
    expect(parseGameLinkInput(`http://localhost:5555/games/${PRETTY_ID}`)).toEqual({
      gameId: GAME_ID,
    })
    expect(parseGameLinkInput(`http://localhost:5556/games/${PRETTY_ID}`)).toBeUndefined()
  })

  test.each(['shieldbattery', 'shieldbattery-staging', 'shieldbattery-local', 'SHIELDBATTERY'])(
    'accepts %s links with both a tab and a replay timestamp',
    scheme => {
      expect(parseGameLinkInput(`${scheme}://games/${PRETTY_ID}/build-orders?t=90`)).toEqual({
        gameId: GAME_ID,
        subPage: ResultsSubPage.BuildOrders,
        timestampSeconds: 90,
      })
    },
  )

  test.each([
    ['summary', ResultsSubPage.Summary],
    ['stats/', ResultsSubPage.Stats],
    ['unknown-subpage', undefined],
  ])('handles the results tab %s', (tab, subPage) => {
    expect(parseGameLinkInput(`${GAME_URL}/${tab}`)).toEqual({ gameId: GAME_ID, subPage })
  })

  test.each([
    ['12:34', 754],
    ['1:02:03', 3723],
    ['90', 90],
    ['12m34s', 754],
    ['nope', undefined],
    ['0', undefined],
  ])('handles replay time %s without losing the tab', (time, timestampSeconds) => {
    expect(parseGameLinkInput(`${GAME_URL}/stats?t=${time}`)).toEqual({
      gameId: GAME_ID,
      subPage: ResultsSubPage.Stats,
      timestampSeconds,
    })
  })

  test.each([
    '',
    '   ',
    'hello there',
    PRETTY_ID.slice(1),
    GAME_ID,
    `/games/${PRETTY_ID}`,
    'https://shieldbattery.net/games/invalid',
    `https://shieldbattery.net/games/${GAME_ID}`,
    `https://shieldbattery.net/lobbies/${PRETTY_ID}`,
    `${GAME_URL}/stats/extra`,
    `https://example.com/games/${PRETTY_ID}`,
    `https://shieldbattery.net.example.com/games/${PRETTY_ID}`,
    `http://shieldbattery.net/games/${PRETTY_ID}`,
    `http://example.com/games/${PRETTY_ID}`,
    `shieldbattery://lobbies/${PRETTY_ID}`,
    `shieldbattery-evil://games/${PRETTY_ID}`,
    `shieldbatteryx://games/${PRETTY_ID}`,
  ])('rejects "%s"', input => {
    expect(parseGameLinkInput(input)).toBeUndefined()
  })
})
