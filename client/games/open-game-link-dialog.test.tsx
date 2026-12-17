import { fireEvent, render, screen } from '@testing-library/react'
import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'
import { beforeAll, describe, expect, test, vi } from 'vitest'
import { encodePrettyId } from '../../common/pretty-id'
import { KeyListenerBoundary } from '../keyboard/key-listener'
import { OpenGameLinkDialog } from './open-game-link-dialog'

const PRETTY_ID = encodePrettyId('5eed0000-0000-0000-0000-000000000042')

beforeAll(async () => {
  await i18next
    .use(initReactI18next)
    .init({ lng: 'en', resources: {}, interpolation: { escapeValue: false } })
})

function renderDialog() {
  const close = vi.fn()
  const onCancel = vi.fn()
  render(<OpenGameLinkDialog close={close} onCancel={onCancel} />, { wrapper: KeyListenerBoundary })
  return { close, onCancel, input: screen.getByTestId('open-game-link-input') }
}

describe('client/games/open-game-link-dialog', () => {
  test('keeps invalid input editable and opens the corrected link with its tab and replay time', () => {
    using push = vi.spyOn(history, 'pushState').mockImplementation(() => {})
    const { close, input } = renderDialog()
    fireEvent.change(input, { target: { value: `https://example.com/games/${PRETTY_ID}` } })
    fireEvent.click(screen.getByTestId('open-game-link-submit-button'))
    expect(screen.queryByText('Enter a valid ShieldBattery game link or ID.')).not.toBeNull()
    expect(close).not.toHaveBeenCalled()
    expect(push).not.toHaveBeenCalled()

    fireEvent.change(input, {
      target: { value: `shieldbattery://games/${PRETTY_ID}/stats?t=90&post-game` },
    })
    expect(screen.queryByText('Enter a valid ShieldBattery game link or ID.')).toBeNull()
    fireEvent.submit(input.closest('form')!)
    expect(close).toHaveBeenCalledOnce()
    expect(push).toHaveBeenCalledWith(null, '', `/games/${PRETTY_ID}/stats?t=1m30s`)
  })

  test.each([
    [PRETTY_ID, `/games/${PRETTY_ID}/`],
    [`https://shieldbattery.net/games/${PRETTY_ID}?t=12:34`, `/games/${PRETTY_ID}?t=12m34s`],
    [`shieldbattery://games/${PRETTY_ID}/stats?t=nope`, `/games/${PRETTY_ID}/stats`],
  ])('opens %s on the results page', (value, destination) => {
    using push = vi.spyOn(history, 'pushState').mockImplementation(() => {})
    const { close, input } = renderDialog()
    fireEvent.change(input, { target: { value } })
    fireEvent.click(screen.getByTestId('open-game-link-submit-button'))
    expect(close).toHaveBeenCalledOnce()
    expect(push).toHaveBeenCalledWith(null, '', destination)
  })

  test('canceling a valid game ID does not navigate', () => {
    using push = vi.spyOn(history, 'pushState').mockImplementation(() => {})
    const { onCancel, input } = renderDialog()
    fireEvent.change(input, { target: { value: PRETTY_ID } })
    fireEvent.click(screen.getByText('Cancel'))
    expect(onCancel).toHaveBeenCalledOnce()
    expect(push).not.toHaveBeenCalled()
  })
})
